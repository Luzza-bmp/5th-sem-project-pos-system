def test_ai_restock_store_scoped_matching_resolution_and_idempotent_approval(client):
    reg_a = client.post(
        "/api/v1/auth/register",
        json={"email": "a@store.np", "full_name": "Owner A", "password": "Password123!"},
    )
    headers_a = {"Authorization": f"Bearer {reg_a.json()['access_token']}"}
    store_a = client.post("/api/v1/stores", json={"name": "Store A"}, headers=headers_a).json()

    reg_b = client.post(
        "/api/v1/auth/register",
        json={"email": "b@store.np", "full_name": "Owner B", "password": "Password123!"},
    )
    headers_b = {"Authorization": f"Bearer {reg_b.json()['access_token']}"}
    store_b = client.post("/api/v1/stores", json={"name": "Store B"}, headers=headers_b).json()

    prod_a1 = client.post(
        f"/api/v1/stores/{store_a['id']}/products",
        json={"name": "Wai Wai Chicken", "unit_price": "25.00", "stock_qty": 10},
        headers=headers_a,
    ).json()
    prod_a2 = client.post(
        f"/api/v1/stores/{store_a['id']}/products",
        json={"name": "Basmati Rice 5kg", "unit_price": "850.00", "stock_qty": 5},
        headers=headers_a,
    ).json()
    # Product in Store B must NEVER be matched for Store A
    client.post(
        f"/api/v1/stores/{store_b['id']}/products",
        json={"name": "Galaxy Chocolate", "unit_price": "150.00", "stock_qty": 20},
        headers=headers_b,
    )

    # Unparseable instruction returns 422
    bad_ai = client.post(
        f"/api/v1/stores/{store_a['id']}/restock/propose",
        json={"instruction_text": "hello there how are you"},
        headers=headers_a,
    )
    assert bad_ai.status_code == 422

    # Propose restock with one matchable item and one unmatched item (that only exists in Store B)
    batch = client.post(
        f"/api/v1/stores/{store_a['id']}/restock/propose",
        json={"instruction_text": "Add 20 Wai Wai Chicken and 10 Galaxy Chocolate"},
        headers=headers_a,
    )
    assert batch.status_code == 201
    batch_data = batch.json()
    assert len(batch_data["lines"]) == 2

    matched_line = next(l for l in batch_data["lines"] if "Wai Wai" in l["raw_item_name"])
    unmatched_line = next(l for l in batch_data["lines"] if "Galaxy" in l["raw_item_name"])
    assert matched_line["matched_product_id"] == prod_a1["id"]
    assert matched_line["status"] == "pending"
    assert unmatched_line["matched_product_id"] is None
    assert unmatched_line["status"] == "unmatched"

    # Stock MUST NOT have changed before approval
    prods_before = client.get(f"/api/v1/stores/{store_a['id']}/products", headers=headers_a).json()
    assert next(p for p in prods_before if p["id"] == prod_a1["id"])["stock_qty"] == 10

    # Approving an unmatched line fails until resolved
    bad_approve = client.post(
        f"/api/v1/stores/{store_a['id']}/restock/batches/{batch_data['id']}/review",
        json={"decisions": [{"line_id": unmatched_line["id"], "action": "approve"}]},
        headers=headers_a,
    )
    assert bad_approve.status_code == 400

    # Resolve unmatched line to prod_a2 in Store A, then approve both
    resolved = client.post(
        f"/api/v1/stores/{store_a['id']}/restock/batches/{batch_data['id']}/lines/{unmatched_line['id']}/resolve",
        json={"product_id": prod_a2["id"]},
        headers=headers_a,
    )
    assert resolved.status_code == 200

    approved = client.post(
        f"/api/v1/stores/{store_a['id']}/restock/batches/{batch_data['id']}/review",
        json={
            "decisions": [
                {"line_id": matched_line["id"], "action": "approve"},
                {"line_id": unmatched_line["id"], "action": "reject"},
            ]
        },
        headers=headers_a,
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "partially_approved"

    # Repeated approval call must be idempotent (stock stays 30, not 50!)
    client.post(
        f"/api/v1/stores/{store_a['id']}/restock/batches/{batch_data['id']}/review",
        json={"decisions": [{"line_id": matched_line["id"], "action": "approve"}]},
        headers=headers_a,
    )

    prods_after = client.get(f"/api/v1/stores/{store_a['id']}/products", headers=headers_a).json()
    assert next(p for p in prods_after if p["id"] == prod_a1["id"])["stock_qty"] == 30
    assert next(p for p in prods_after if p["id"] == prod_a2["id"])["stock_qty"] == 5


def test_groq_extraction_validation_closest_note_and_final_quantity_override(client, monkeypatch):
    from unittest.mock import MagicMock
    from fastapi import HTTPException
    from app.config import get_settings
    from app.services.ai_restock_service import _extract_with_groq

    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "groq@store.np", "full_name": "Groq Owner", "password": "Password123!"},
    )
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    store = client.post("/api/v1/stores", json={"name": "Groq Mart"}, headers=headers).json()
    prod = client.post(
        f"/api/v1/stores/{store['id']}/products",
        json={"name": "Sunflower Oil 1L", "unit_price": "250.00", "stock_qty": 4},
        headers=headers,
    ).json()

    monkeypatch.setattr(get_settings(), "groq_api_key", "test-groq-key")

    def _mock_groq_factory(content: str):
        mock_completion = MagicMock()
        mock_completion.choices = [MagicMock(message=MagicMock(content=content))]
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_completion
        return mock_client

    # Rejects malformed JSON from Groq with 422
    monkeypatch.setattr("app.services.ai_restock_service.Groq", lambda api_key: _mock_groq_factory("{not valid json"))
    try:
        _extract_with_groq("Add 10 Oil")
        assert False, "Expected HTTPException for malformed JSON"
    except HTTPException as exc:
        assert exc.status_code == 422

    # Rejects negative quantity from Groq with 422
    monkeypatch.setattr(
        "app.services.ai_restock_service.Groq",
        lambda api_key: _mock_groq_factory('{"items": [{"item_name": "Oil", "quantity": -5}]}'),
    )
    try:
        _extract_with_groq("Remove 5 Oil")
        assert False, "Expected HTTPException for negative quantity"
    except HTTPException as exc:
        assert exc.status_code == 422

    # Valid Groq extraction + closest-match note for unmatched line + final_quantity override
    monkeypatch.setattr(
        "app.services.ai_restock_service.Groq",
        lambda api_key: _mock_groq_factory(
            '{"items": ['
            '{"item_name": "Sunflower Oil 1L", "quantity": 10, "unit_note": "bottles"},'
            '{"item_name": "Dragon Fruit Juice", "quantity": 5, "unit_note": null}'
            "]}"
        ),
    )
    propose = client.post(
        f"/api/v1/stores/{store['id']}/restock/propose",
        json={"instruction_text": "Restock 10 bottles Sunflower Oil 1L and 5 Dragon Fruit Juice"},
        headers=headers,
    )
    assert propose.status_code == 201
    batch = propose.json()
    assert batch["ai_provider"] == "groq"

    matched_line = next(l for l in batch["lines"] if l["matched_product_id"] == prod["id"])
    unmatched_line = next(l for l in batch["lines"] if l["matched_product_id"] is None)
    assert unmatched_line["note"] and "Unmatched (closest:" in unmatched_line["note"]

    review = client.post(
        f"/api/v1/stores/{store['id']}/restock/batches/{batch['id']}/review",
        json={"decisions": [{"line_id": matched_line["id"], "action": "approve", "final_quantity": 7}]},
        headers=headers,
    )
    assert review.status_code == 200
    updated_line = next(l for l in review.json()["lines"] if l["id"] == matched_line["id"])
    assert updated_line["requested_qty"] == 7

    prods = client.get(f"/api/v1/stores/{store['id']}/products", headers=headers).json()
    assert next(p for p in prods if p["id"] == prod["id"])["stock_qty"] == 11


def test_default_groq_model_uses_active_model():
    from app.config import Settings

    assert Settings.model_fields["groq_model"].default == "openai/gpt-oss-120b"


def test_groq_fallback_logs_warning(monkeypatch, caplog):
    import logging
    from unittest.mock import MagicMock
    from app.config import get_settings
    from app.services.ai_restock_service import _extract_with_groq

    monkeypatch.setattr(get_settings(), "groq_api_key", "test-groq-key")
    mock_client = MagicMock()
    mock_client.chat.completions.create.side_effect = RuntimeError("model_not_found")
    monkeypatch.setattr("app.services.ai_restock_service.Groq", lambda api_key: mock_client)

    with caplog.at_level(logging.WARNING, logger="pasaley.ai_restock"):
        parsed, provider = _extract_with_groq("Add 5 Wai Wai")

    assert provider == "fallback"
    assert len(parsed.items) == 1
    assert parsed.items[0].item_name == "Wai Wai"
    assert parsed.items[0].quantity == 5
    assert any("Groq restock extraction failed" in rec.message for rec in caplog.records)
