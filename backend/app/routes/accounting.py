from decimal import Decimal, ROUND_HALF_UP
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import StoreContext, require_permission, resolve_member_permissions
from app.models.accounting import CashAccount, FinancialEntry, LedgerCategory
from app.models.invoice import Invoice
from app.models.party import Party
from app.schemas.common import MAX_NUMERIC_12_2, require_non_blank
from app.services.audit_service import log_audit

router = APIRouter(prefix="/stores/{store_id}/accounting", tags=["Accounting & Cash"])


def _money(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class CategoryCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["income", "expense"]
    description: str | None = None

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return require_non_blank(value, min_length=1, field_label="name")


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    store_id: uuid.UUID
    name: str
    kind: str
    description: str | None
    created_at: datetime


class CashAccountCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    account_type: Literal["cash", "bank"] = "cash"
    balance: Decimal = Field(default=Decimal("0.00"), max_digits=12, decimal_places=2)
    is_default: bool = False

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return require_non_blank(value, min_length=1, field_label="name")


class CashAccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    store_id: uuid.UUID
    name: str
    account_type: str
    balance: Decimal
    is_default: bool
    created_at: datetime


class EntryCreateRequest(BaseModel):
    entry_type: Literal["income", "expense"]
    category_id: uuid.UUID | None = None
    cash_account_id: uuid.UUID | None = None
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    description: str = Field(min_length=1, max_length=255)

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str) -> str:
        return require_non_blank(value, min_length=1, field_label="description")


class EntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    store_id: uuid.UUID
    entry_type: str
    category_id: uuid.UUID | None
    cash_account_id: uuid.UUID | None
    amount: Decimal
    description: str
    entry_date: datetime
    created_at: datetime


_DEFAULT_CATEGORIES = (
    ("Product Sales", "income", "POS retail income"),
    ("Other Income", "income", "Miscellaneous store income"),
    ("Rent & Utilities", "expense", "Shop rent, electricity, internet"),
    ("Inventory Purchase", "expense", "Supplier stock purchases"),
    ("Staff Salary", "expense", "Monthly staff payroll"),
)


def seed_store_accounting_defaults(db: Session, store_id: uuid.UUID) -> None:
    """Idempotently seed default cash account and ledger categories for a store."""
    try:
        dialect_name = db.get_bind().dialect.name
    except Exception:
        dialect_name = ""
    if dialect_name == "postgresql":
        # Transaction-scoped advisory lock serializes parallel initial GETs under RLS.
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(CAST(:sid AS text)))"),
            {"sid": str(store_id)},
        )

    need_account = db.query(CashAccount.id).filter(CashAccount.store_id == store_id).first() is None
    need_categories = db.query(LedgerCategory.id).filter(LedgerCategory.store_id == store_id).first() is None
    if not need_account and not need_categories:
        return

    if dialect_name == "postgresql":
        if need_account:
            db.execute(
                pg_insert(CashAccount)
                .values(
                    id=uuid.uuid4(),
                    store_id=store_id,
                    name="Main Cash Drawer",
                    account_type="cash",
                    balance=Decimal("0.00"),
                    is_default=True,
                )
                .on_conflict_do_nothing(constraint="uq_cash_account_store_name")
            )
        if need_categories:
            db.execute(
                pg_insert(LedgerCategory)
                .values([
                    {
                        "id": uuid.uuid4(),
                        "store_id": store_id,
                        "name": name,
                        "kind": kind,
                        "description": description,
                    }
                    for name, kind, description in _DEFAULT_CATEGORIES
                ])
                .on_conflict_do_nothing(constraint="uq_ledger_category_store_kind_name")
            )
    elif dialect_name == "sqlite":
        if need_account:
            db.execute(
                sqlite_insert(CashAccount)
                .values(
                    id=uuid.uuid4(),
                    store_id=store_id,
                    name="Main Cash Drawer",
                    account_type="cash",
                    balance=Decimal("0.00"),
                    is_default=True,
                )
                .on_conflict_do_nothing(index_elements=["store_id", "name"])
            )
        if need_categories:
            db.execute(
                sqlite_insert(LedgerCategory)
                .values([
                    {
                        "id": uuid.uuid4(),
                        "store_id": store_id,
                        "name": name,
                        "kind": kind,
                        "description": description,
                    }
                    for name, kind, description in _DEFAULT_CATEGORIES
                ])
                .on_conflict_do_nothing(index_elements=["store_id", "kind", "name"])
            )
    else:
        if need_account:
            db.add(
                CashAccount(
                    store_id=store_id,
                    name="Main Cash Drawer",
                    account_type="cash",
                    balance=Decimal("0.00"),
                    is_default=True,
                )
            )
        if need_categories:
            db.add_all([
                LedgerCategory(store_id=store_id, name=name, kind=kind, description=description)
                for name, kind, description in _DEFAULT_CATEGORIES
            ])
    db.flush()


def _can_write_accounting(ctx: StoreContext) -> bool:
    return "accounting:write" in resolve_member_permissions(
        ctx.membership.role,
        ctx.membership.custom_permissions_json,
    )


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(
    kind: Literal["income", "expense"] | None = Query(default=None),
    ctx: StoreContext = Depends(require_permission("accounting:read")),
    db: Session = Depends(get_db),
):
    # Read-only accounting:read users must not trigger INSERTs under PostgreSQL RLS;
    # POST /stores already seeds defaults as owner, and accounting:write users self-heal legacy stores.
    if _can_write_accounting(ctx):
        seed_store_accounting_defaults(db, ctx.store.id)
        db.commit()
    query = db.query(LedgerCategory).filter(LedgerCategory.store_id == ctx.store.id)
    if kind:
        query = query.filter(LedgerCategory.kind == kind)
    return query.order_by(LedgerCategory.kind.asc(), LedgerCategory.name.asc()).all()


@router.post("/categories", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
def create_category(
    payload: CategoryCreateRequest,
    ctx: StoreContext = Depends(require_permission("accounting:write")),
    db: Session = Depends(get_db),
):
    cat = LedgerCategory(
        store_id=ctx.store.id,
        name=payload.name.strip(),
        kind=payload.kind,
        description=payload.description,
    )
    db.add(cat)
    try:
        db.flush()
        log_audit(
            db,
            store_id=ctx.store.id,
            actor_user_id=ctx.user.id,
            actor_name=ctx.user.full_name or ctx.user.email,
            action="accounting.category_created",
            entity_type="ledger_category",
            entity_id=str(cat.id),
            summary=f"Created {cat.kind} category '{cat.name}'",
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A {payload.kind} category with this name already exists.",
        ) from exc
    db.refresh(cat)
    return cat


@router.get("/accounts", response_model=list[CashAccountOut])
def list_cash_accounts(
    ctx: StoreContext = Depends(require_permission("accounting:read")),
    db: Session = Depends(get_db),
):
    if _can_write_accounting(ctx):
        seed_store_accounting_defaults(db, ctx.store.id)
        db.commit()
    return (
        db.query(CashAccount)
        .filter(CashAccount.store_id == ctx.store.id)
        .order_by(CashAccount.created_at.asc(), CashAccount.id.asc())
        .all()
    )


@router.post("/accounts", response_model=CashAccountOut, status_code=status.HTTP_201_CREATED)
def create_cash_account(
    payload: CashAccountCreateRequest,
    ctx: StoreContext = Depends(require_permission("accounting:write")),
    db: Session = Depends(get_db),
):
    acc = CashAccount(
        store_id=ctx.store.id,
        name=payload.name.strip(),
        account_type=payload.account_type,
        balance=payload.balance,
        is_default=payload.is_default,
    )
    try:
        if payload.is_default:
            try:
                dialect_name = db.get_bind().dialect.name
            except Exception:
                dialect_name = ""
            if dialect_name == "postgresql":
                db.execute(
                    text("SELECT pg_advisory_xact_lock(hashtext(CAST(:sid AS text)))"),
                    {"sid": str(ctx.store.id)},
                )
            existing_defaults = (
                db.query(CashAccount)
                .filter(CashAccount.store_id == ctx.store.id, CashAccount.is_default.is_(True))
                .with_for_update()
                .all()
            )
            for existing in existing_defaults:
                existing.is_default = False
            if existing_defaults:
                db.flush()

        db.add(acc)
        db.flush()
        log_audit(
            db,
            store_id=ctx.store.id,
            actor_user_id=ctx.user.id,
            actor_name=ctx.user.full_name or ctx.user.email,
            action="accounting.account_created",
            entity_type="cash_account",
            entity_id=str(acc.id),
            summary=f"Created {acc.account_type} account '{acc.name}'",
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        err_msg = str(getattr(exc, "orig", exc))
        if "uq_cash_account_store_default" in err_msg:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A default cash account already exists for this store.",
            ) from exc
        if "uq_cash_account_store_name" in err_msg or "cash_accounts.store_id, cash_accounts.name" in err_msg:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A cash account with this name already exists.",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Could not create cash account due to a conflict.",
        ) from exc
    db.refresh(acc)
    return acc


@router.get("/entries", response_model=list[EntryOut])
def list_entries(
    entry_type: Literal["income", "expense"] | None = Query(default=None),
    ctx: StoreContext = Depends(require_permission("accounting:read")),
    db: Session = Depends(get_db),
):
    query = db.query(FinancialEntry).filter(FinancialEntry.store_id == ctx.store.id)
    if entry_type:
        query = query.filter(FinancialEntry.entry_type == entry_type)
    return query.order_by(FinancialEntry.entry_date.desc(), FinancialEntry.id.desc()).limit(200).all()


@router.post("/entries", response_model=EntryOut, status_code=status.HTTP_201_CREATED)
def create_entry(
    payload: EntryCreateRequest,
    ctx: StoreContext = Depends(require_permission("accounting:write")),
    db: Session = Depends(get_db),
):
    if payload.category_id is not None:
        cat = (
            db.query(LedgerCategory)
            .filter(LedgerCategory.id == payload.category_id, LedgerCategory.store_id == ctx.store.id)
            .first()
        )
        if cat is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found")
        if cat.kind != payload.entry_type:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Category '{cat.name}' is for {cat.kind} entries, not {payload.entry_type}",
            )

    if payload.cash_account_id:
        acc = (
            db.query(CashAccount)
            .filter(CashAccount.id == payload.cash_account_id, CashAccount.store_id == ctx.store.id)
            .with_for_update()
            .first()
        )
        if acc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cash account not found")
        new_balance = (
            acc.balance + payload.amount
            if payload.entry_type == "income"
            else acc.balance - payload.amount
        )
        if abs(new_balance) > MAX_NUMERIC_12_2:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Resulting cash account balance exceeds maximum allowed precision",
            )
        acc.balance = new_balance

    entry = FinancialEntry(
        store_id=ctx.store.id,
        entry_type=payload.entry_type,
        category_id=payload.category_id,
        cash_account_id=payload.cash_account_id,
        amount=payload.amount,
        description=payload.description.strip(),
        created_by_user_id=ctx.user.id,
    )
    db.add(entry)
    db.flush()
    log_audit(
        db,
        store_id=ctx.store.id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
        action=f"accounting.{payload.entry_type}",
        entity_type="financial_entry",
        entity_id=str(entry.id),
        summary=f"Recorded {payload.entry_type} of {payload.amount}: {payload.description}",
    )
    db.commit()
    db.refresh(entry)
    return entry


@router.get("/statement")
def get_financial_statement(
    ctx: StoreContext = Depends(require_permission("accounting:read")),
    db: Session = Depends(get_db),
):
    gross_pos_sales_raw = (
        db.query(func.coalesce(func.sum(Invoice.total), 0))
        .filter(Invoice.store_id == ctx.store.id, Invoice.status == "paid", Invoice.order_type == "sale")
        .scalar()
    )
    pos_sales_tax_raw = (
        db.query(func.coalesce(func.sum(Invoice.tax_amount), 0))
        .filter(Invoice.store_id == ctx.store.id, Invoice.status == "paid", Invoice.order_type == "sale")
        .scalar()
    )
    pos_purchases_raw = (
        db.query(func.coalesce(func.sum(Invoice.total), 0))
        .filter(Invoice.store_id == ctx.store.id, Invoice.status == "paid", Invoice.order_type == "purchase")
        .scalar()
    )
    manual_income_raw = (
        db.query(func.coalesce(func.sum(FinancialEntry.amount), 0))
        .filter(FinancialEntry.store_id == ctx.store.id, FinancialEntry.entry_type == "income")
        .scalar()
    )
    manual_expense_raw = (
        db.query(func.coalesce(func.sum(FinancialEntry.amount), 0))
        .filter(FinancialEntry.store_id == ctx.store.id, FinancialEntry.entry_type == "expense")
        .scalar()
    )
    total_cash_raw = (
        db.query(func.coalesce(func.sum(CashAccount.balance), 0))
        .filter(CashAccount.store_id == ctx.store.id)
        .scalar()
    )
    total_receivables_raw = (
        db.query(func.coalesce(func.sum(Party.receivable_balance), 0))
        .filter(Party.store_id == ctx.store.id)
        .scalar()
    )
    total_payables_raw = (
        db.query(func.coalesce(func.sum(Party.payable_balance), 0))
        .filter(Party.store_id == ctx.store.id)
        .scalar()
    )

    gross_pos_sales = Decimal(str(gross_pos_sales_raw))
    pos_sales_tax = Decimal(str(pos_sales_tax_raw))
    pos_sales_net = gross_pos_sales - pos_sales_tax
    pos_purchases = Decimal(str(pos_purchases_raw))
    manual_income = Decimal(str(manual_income_raw))
    manual_expense = Decimal(str(manual_expense_raw))
    total_cash = Decimal(str(total_cash_raw))
    total_receivables = Decimal(str(total_receivables_raw))
    total_payables = Decimal(str(total_payables_raw))

    total_income = pos_sales_net + manual_income
    total_expense = pos_purchases + manual_expense
    net_profit = total_income - total_expense
    net_position = total_cash + total_receivables - total_payables

    return {
        "currency_code": ctx.store.currency_code,
        "income": {
            "gross_pos_sales": _money(gross_pos_sales),
            "tax_collected": _money(pos_sales_tax),
            "pos_sales": _money(pos_sales_net),
            "other_income": _money(manual_income),
            "total_income": _money(total_income),
        },
        "expenses": {
            "pos_purchases": _money(pos_purchases),
            "operating_expenses": _money(manual_expense),
            "total_expenses": _money(total_expense),
        },
        "net_profit": _money(net_profit),
        "balance_sheet": {
            "cash_and_bank": _money(total_cash),
            "accounts_receivable": _money(total_receivables),
            "accounts_payable": _money(total_payables),
            "net_position": _money(net_position),
        },
    }
