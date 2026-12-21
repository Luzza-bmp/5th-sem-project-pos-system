import uuid
from unittest.mock import MagicMock, patch
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.product import Product
from app.models.restock_batch import RestockBatch
from app.models.restock_line import RestockLine
from app.models.stock_movement import StockMovement
from app.schemas.ai import GroqExtractionResult
from app.services.ai_service_restock import (
    LineApprovalDecision,
    approve_restock_batch,
    create_restock_proposal,
    extract_items_from_prompt,
)

# Use an isolated in-memory SQLite DB for fast unit tests
# (Note: If your models use PostgreSQL-specific UUID types that fail on SQLite,
# point this to a dedicated local/test Postgres DB URL instead.)
SQLALCHEMY_TEST_URL = "sqlite:///:memory:"
engine = create_engine(SQLALCHEMY_TEST_URL, connect_args={
                       "check_same_thread": False})
TestingSessionLocal = sessionmaker(
    bind=engine, autoflush=False, autocommit=False)


@pytest.fixture
def db_session():
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


def mock_groq_response(json_payload: str):
    mock_completion = MagicMock()
    mock_completion.choices = [
        MagicMock(message=MagicMock(content=json_payload))]
    return mock_completion


# --- Test 1: Badly Formatted Output ---
@patch("app.services.ai_service_restock.client.chat.completions.create")
def test_rejects_malformed_llm_json(mock_create):
    mock_create.return_value = mock_groq_response("{not valid json")
    with pytest.raises(ValidationError):
        extract_items_from_prompt("Add 10 Wai Wai")


# --- Test 2: Negative or Zero Quantities ---
@patch("app.services.ai_service_restock.client.chat.completions.create")
def test_rejects_negative_or_zero_quantities(mock_create):
    bad_payload = '{"items": [{"ai_product_name": "Wai Wai", "suggested_quantity": -5}]}'
    mock_create.return_value = mock_groq_response(bad_payload)
    with pytest.raises(ValidationError):
        extract_items_from_prompt("Remove 5 Wai Wai")


# --- Test 3 & 4: Store-Scoped Matching & Unmatched Products ---
@patch("app.services.ai_service_restock.client.chat.completions.create")
def test_store_scoped_matching_and_unmatched_items(mock_create, db_session):
    store_a = uuid.uuid4()
    store_b = uuid.uuid4()
    user_id = uuid.uuid4()

    # Seed products in Store A and Store B
    prod_a = Product(id=uuid.uuid4(), store_id=store_a,
                     name="Wai Wai Noodles", price=20, stock=10)
    prod_b = Product(id=uuid.uuid4(), store_id=store_b,
                     name="Coca Cola 500ml", price=60, stock=15)
    db_session.add_all([prod_a, prod_b])
    db_session.commit()

    # Prompt mentions Wai Wai (exists in Store A), Coke (exists ONLY in Store B), and Unknown Item
    llm_json = """
    {
        "items": [
            {"ai_product_name": "waiwai noodles", "suggested_quantity": 25, "note": "packets"},
            {"ai_product_name": "Coca Cola 500ml", "suggested_quantity": 12, "note": null},
            {"ai_product_name": "Dragon Fruit Juice", "suggested_quantity": 5, "note": null}
        ]
    }
    """
    mock_create.return_value = mock_groq_response(llm_json)

    batch, lines = create_restock_proposal(
        db=db_session,
        store_id=store_a,
        user_id=user_id,
        prompt="Restock 25 packets of waiwai noodles, 12 Coca Cola 500ml, and 5 Dragon Fruit Juice",
    )

    assert batch.status == "pending"
    assert len(lines) == 3

    # 1. Wai Wai matches Store A's product
    assert lines[0].product_id == prod_a.id
    # 2. Coca Cola exists in Store B, so it MUST NOT match in Store A
    assert lines[1].product_id is None
    # 3. Unknown item stays unmatched
    assert lines[2].product_id is None
    # 4. Live stock has NOT changed before approval
    db_session.refresh(prod_a)
    assert prod_a.stock == 10


# --- Test 5: Approval, Rejection & Repeated Approval Prevention ---
@patch("app.services.ai_service_restock.client.chat.completions.create")
def test_approval_updates_stock_once_and_blocks_duplicates(mock_create, db_session):
    store_id = uuid.uuid4()
    user_id = uuid.uuid4()

    prod_1 = Product(id=uuid.uuid4(), store_id=store_id,
                     name="Sunflower Oil 1L", price=250, stock=4)
    prod_2 = Product(id=uuid.uuid4(), store_id=store_id,
                     name="Basmati Rice 5kg", price=900, stock=8)
    db_session.add_all([prod_1, prod_2])
    db_session.commit()

    llm_json = """
    {
        "items": [
            {"ai_product_name": "Sunflower Oil 1L", "suggested_quantity": 10, "note": null},
            {"ai_product_name": "Basmati Rice 5kg", "suggested_quantity": 3, "note": null}
        ]
    }
    """
    mock_create.return_value = mock_groq_response(llm_json)

    batch, lines = create_restock_proposal(
        db=db_session,
        store_id=store_id,
        user_id=user_id,
        prompt="Add 10 Sunflower Oil 1L and 3 Basmati Rice 5kg",
    )

    decisions = [
        LineApprovalDecision(line_id=lines[0].id, action="approve"),
        LineApprovalDecision(line_id=lines[1].id, action="reject"),
    ]

    # First approval succeeds
    updated_batch, _ = approve_restock_batch(
        db=db_session,
        store_id=store_id,
        batch_id=batch.id,
        user_id=user_id,
        decisions=decisions,
    )

    db_session.refresh(prod_1)
    db_session.refresh(prod_2)

    assert updated_batch.status == "completed"
    assert prod_1.stock == 14  # 4 + 10
    assert prod_2.stock == 8   # Rejected, so unchanged

    # Verify audit record was created
    movements = db_session.query(
        StockMovement).filter_by(store_id=store_id).all()
    assert len(movements) == 1
    assert movements[0].quantity_change == 10
    assert movements[0].movement_type == "restock"

    # Repeated approval MUST be rejected (HTTP 409)
    with pytest.raises(HTTPException) as exc_info:
        approve_restock_batch(
            db=db_session,
            store_id=store_id,
            batch_id=batch.id,
            user_id=user_id,
            decisions=decisions,
        )
    assert exc_info.value.status_code == 409
