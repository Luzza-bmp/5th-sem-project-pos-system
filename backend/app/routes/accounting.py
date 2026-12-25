from decimal import Decimal
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import StoreContext, require_permission
from app.models.accounting import CashAccount, FinancialEntry, LedgerCategory
from app.models.invoice import Invoice
from app.models.party import Party
from app.services.audit_service import log_audit

router = APIRouter(prefix="/stores/{store_id}/accounting", tags=["Accounting & Cash"])


class CategoryCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["income", "expense"]
    description: str | None = None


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
    balance: Decimal = Field(default=Decimal("0.00"))
    is_default: bool = False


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


def _ensure_defaults(db: Session, store_id: uuid.UUID) -> None:
    if db.query(CashAccount).filter(CashAccount.store_id == store_id).count() == 0:
        db.add(CashAccount(store_id=store_id, name="Main Cash Drawer", account_type="cash", balance=Decimal("0.00"), is_default=True))
    if db.query(LedgerCategory).filter(LedgerCategory.store_id == store_id).count() == 0:
        db.add_all([
            LedgerCategory(store_id=store_id, name="Product Sales", kind="income", description="POS retail income"),
            LedgerCategory(store_id=store_id, name="Other Income", kind="income", description="Miscellaneous store income"),
            LedgerCategory(store_id=store_id, name="Rent & Utilities", kind="expense", description="Shop rent, electricity, internet"),
            LedgerCategory(store_id=store_id, name="Inventory Purchase", kind="expense", description="Supplier stock purchases"),
            LedgerCategory(store_id=store_id, name="Staff Salary", kind="expense", description="Monthly staff payroll"),
        ])
    db.flush()


@router.get("/categories", response_model=list[CategoryOut])
def list_categories(
    kind: Literal["income", "expense"] | None = Query(default=None),
    ctx: StoreContext = Depends(require_permission("accounting:read")),
    db: Session = Depends(get_db),
):
    _ensure_defaults(db, ctx.store.id)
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
    db.commit()
    db.refresh(cat)
    return cat


@router.get("/accounts", response_model=list[CashAccountOut])
def list_cash_accounts(
    ctx: StoreContext = Depends(require_permission("accounting:read")),
    db: Session = Depends(get_db),
):
    _ensure_defaults(db, ctx.store.id)
    db.commit()
    return db.query(CashAccount).filter(CashAccount.store_id == ctx.store.id).order_by(CashAccount.created_at.asc()).all()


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
    db.add(acc)
    db.commit()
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
    return query.order_by(FinancialEntry.entry_date.desc()).limit(200).all()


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
        acc = db.query(CashAccount).filter(CashAccount.id == payload.cash_account_id, CashAccount.store_id == ctx.store.id).first()
        if acc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Cash account not found")
        if payload.entry_type == "income":
            acc.balance += payload.amount
        else:
            acc.balance -= payload.amount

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
    log_audit(
        db,
        store_id=ctx.store.id,
        actor_user_id=ctx.user.id,
        actor_name=ctx.user.full_name or ctx.user.email,
        action=f"accounting.{payload.entry_type}",
        entity_type="financial_entry",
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
    _ensure_defaults(db, ctx.store.id)
    db.commit()

    pos_sales = (
        db.query(func.coalesce(func.sum(Invoice.total), 0))
        .filter(Invoice.store_id == ctx.store.id, Invoice.status == "paid", Invoice.order_type == "sale")
        .scalar()
    )
    pos_purchases = (
        db.query(func.coalesce(func.sum(Invoice.total), 0))
        .filter(Invoice.store_id == ctx.store.id, Invoice.status == "paid", Invoice.order_type == "purchase")
        .scalar()
    )
    manual_income = (
        db.query(func.coalesce(func.sum(FinancialEntry.amount), 0))
        .filter(FinancialEntry.store_id == ctx.store.id, FinancialEntry.entry_type == "income")
        .scalar()
    )
    manual_expense = (
        db.query(func.coalesce(func.sum(FinancialEntry.amount), 0))
        .filter(FinancialEntry.store_id == ctx.store.id, FinancialEntry.entry_type == "expense")
        .scalar()
    )
    total_cash = (
        db.query(func.coalesce(func.sum(CashAccount.balance), 0))
        .filter(CashAccount.store_id == ctx.store.id)
        .scalar()
    )
    total_receivables = (
        db.query(func.coalesce(func.sum(Party.receivable_balance), 0))
        .filter(Party.store_id == ctx.store.id)
        .scalar()
    )
    total_payables = (
        db.query(func.coalesce(func.sum(Party.payable_balance), 0))
        .filter(Party.store_id == ctx.store.id)
        .scalar()
    )

    total_income = Decimal(str(pos_sales)) + Decimal(str(manual_income))
    total_expense = Decimal(str(pos_purchases)) + Decimal(str(manual_expense))
    net_profit = total_income - total_expense

    return {
        "currency_code": ctx.store.currency_code,
        "income": {
            "pos_sales": float(pos_sales),
            "other_income": float(manual_income),
            "total_income": float(total_income),
        },
        "expenses": {
            "pos_purchases": float(pos_purchases),
            "operating_expenses": float(manual_expense),
            "total_expenses": float(total_expense),
        },
        "net_profit": float(net_profit),
        "balance_sheet": {
            "cash_and_bank": float(total_cash),
            "accounts_receivable": float(total_receivables),
            "accounts_payable": float(total_payables),
            "net_position": float(Decimal(str(total_cash)) + Decimal(str(total_receivables)) - Decimal(str(total_payables))),
        },
    }
