import uuid
from datetime import date, datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_active_user, require_admin, require_permission
from app.database.session import get_db
from app.models.models import Expense, Investment, Investor, Property, Seller, SellerAdvance, User
from app.schemas.schemas import (
    ExpenseCreate,
    ExpenseResponse,
    InvestmentCreate,
    InvestmentResponse,
    InvestmentUpdate,
    InvestorCreate,
    InvestorResponse,
    InvestorUpdate,
    SellerAdvanceCreate,
    SellerAdvanceResponse,
    SellerAdvanceUpdate,
)
from app.services.services import generate_sequential_code, list_advances, update_advance_status

router = APIRouter(prefix="/api/finance", tags=["Finance"])

# ==================== ADVANCES ====================
@router.get("/advances", response_model=List[SellerAdvanceResponse])
def get_advances(
    seller_id: Optional[str] = None,
    property_id: Optional[str] = None,
    current_user: User = Depends(require_permission("finance.read")),
    db: Session = Depends(get_db),
):
    return list_advances(db, seller_id, property_id)

@router.post("/advances", response_model=SellerAdvanceResponse, status_code=status.HTTP_201_CREATED)
def add_advance(
    data: SellerAdvanceCreate,
    current_user: User = Depends(require_permission("finance.manage")),
    db: Session = Depends(get_db),
):
    if not data.seller_id or not db.query(Seller).filter(Seller.id == data.seller_id).first():
        raise HTTPException(status_code=400, detail="Valid seller_id is required")
    if data.property_id and not db.query(Property).filter(Property.id == data.property_id).first():
        raise HTTPException(status_code=400, detail="Referenced property does not exist")

    parsed_date = date.today()
    if data.collection_date:
        if isinstance(data.collection_date, date) and not isinstance(data.collection_date, datetime):
            parsed_date = data.collection_date
        elif isinstance(data.collection_date, datetime):
            parsed_date = data.collection_date.date()
        elif isinstance(data.collection_date, str):
            parsed_date = date.fromisoformat(data.collection_date[:10])

    code = generate_sequential_code(db, "ADV", pad=4, start=1001)
    adv = SellerAdvance(
        id=str(uuid.uuid4()),
        code=code,
        seller_id=data.seller_id,
        property_id=data.property_id,
        amount=data.amount,
        collection_date=parsed_date,
        payment_method=data.payment_method,
        transaction_reference=data.transaction_reference or "",
        remarks=data.remarks or "",
        status=data.status,
        recorded_by=current_user.id,
    )
    db.add(adv)
    db.commit()
    db.refresh(adv)
    return adv

@router.put("/advances/{id}", response_model=SellerAdvanceResponse)
def update_advance(
    id: str,
    data: SellerAdvanceUpdate,
    current_user: User = Depends(require_permission("finance.manage")),
    db: Session = Depends(get_db),
):
    adv = update_advance_status(db, id, data, current_user.id)
    if not adv:
        raise HTTPException(status_code=404, detail="Advance not found")
    return adv

# ==================== INVESTMENTS ====================
@router.get("/investments", response_model=List[InvestmentResponse])
def get_investments(
    current_user: User = Depends(require_permission("finance.read")),
    db: Session = Depends(get_db),
):
    invs = db.query(Investment).order_by(Investment.investment_date.desc()).all()
    for inv in invs:
        total_deployed = inv.investment_amount + (inv.additional_expenses or 0)
        net_profit = inv.actual_return - total_deployed if inv.actual_return else 0
        inv.roi = round((net_profit / total_deployed * 100), 2) if total_deployed > 0 else 0
    return invs

@router.post("/investments", response_model=InvestmentResponse, status_code=status.HTTP_201_CREATED)
def add_investment(
    data: InvestmentCreate,
    current_user: User = Depends(require_permission("finance.manage")),
    db: Session = Depends(get_db),
):
    code = generate_sequential_code(db, "INV", pad=4, start=1001)
    inv = Investment(
        id=str(uuid.uuid4()),
        code=code,
        property_id=data.property_id,
        investor_id=data.investor_id,
        investment_amount=data.investment_amount,
        additional_expenses=data.additional_expenses,
        expected_return=data.expected_return,
        actual_return=data.actual_return,
        investment_date=data.investment_date,
        duration_months=data.duration_months,
        status=data.status,
        notes=data.notes or "",
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)
    total_deployed = inv.investment_amount + (inv.additional_expenses or 0)
    net_profit = inv.actual_return - total_deployed if inv.actual_return else 0
    inv.roi = round((net_profit / total_deployed * 100), 2) if total_deployed > 0 else 0
    return inv


@router.put("/investments/{id}", response_model=InvestmentResponse)
def update_investment(
    id: str,
    data: InvestmentUpdate,
    current_user: User = Depends(require_permission("finance.manage")),
    db: Session = Depends(get_db),
):
    inv = db.query(Investment).filter(Investment.id == id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Investment not found")
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(inv, k, v)
    db.commit()
    db.refresh(inv)
    total_deployed = inv.investment_amount + (inv.additional_expenses or 0)
    net_profit = inv.actual_return - total_deployed if inv.actual_return else 0
    inv.roi = round((net_profit / total_deployed * 100), 2) if total_deployed > 0 else 0
    return inv


@router.delete("/investments/{id}", response_model=dict)
def delete_investment(
    id: str,
    current_user: User = Depends(require_permission("finance.manage")),
    db: Session = Depends(get_db),
):
    inv = db.query(Investment).filter(Investment.id == id).first()
    if not inv:
        raise HTTPException(status_code=404, detail="Investment not found")
    db.delete(inv)
    db.commit()
    return {"detail": "Investment deleted"}


# ==================== INVESTORS ====================
@router.get("/investors", response_model=List[InvestorResponse])
def get_investors(
    current_user: User = Depends(require_permission("finance.read")),
    db: Session = Depends(get_db),
):
    return db.query(Investor).order_by(Investor.created_at.desc()).all()


@router.post("/investors", response_model=InvestorResponse, status_code=status.HTTP_201_CREATED)
def add_investor(
    data: InvestorCreate,
    current_user: User = Depends(require_permission("finance.manage")),
    db: Session = Depends(get_db),
):
    investor = Investor(
        id=str(uuid.uuid4()),
        name=data.name,
        phone=data.phone,
        email=data.email,
        notes=data.notes or "",
    )
    db.add(investor)
    db.commit()
    db.refresh(investor)
    return investor


@router.put("/investors/{id}", response_model=InvestorResponse)
def update_investor(
    id: str,
    data: InvestorUpdate,
    current_user: User = Depends(require_permission("finance.manage")),
    db: Session = Depends(get_db),
):
    investor = db.query(Investor).filter(Investor.id == id).first()
    if not investor:
        raise HTTPException(status_code=404, detail="Investor not found")
    for k, v in data.model_dump(exclude_unset=True).items():
        setattr(investor, k, v)
    db.commit()
    db.refresh(investor)
    return investor


@router.delete("/investors/{id}", response_model=dict)
def delete_investor(
    id: str,
    current_user: User = Depends(require_permission("finance.manage")),
    db: Session = Depends(get_db),
):
    investor = db.query(Investor).filter(Investor.id == id).first()
    if not investor:
        raise HTTPException(status_code=404, detail="Investor not found")
    db.delete(investor)
    db.commit()
    return {"detail": "Investor deleted"}


# ==================== EXPENSES ====================
@router.get("/expenses", response_model=List[ExpenseResponse])
def get_expenses(
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    current_user: User = Depends(require_permission("finance.read")),
    db: Session = Depends(get_db),
):
    query = db.query(Expense)
    if entity_type:
        query = query.filter(Expense.entity_type == entity_type)
    if entity_id:
        query = query.filter(Expense.entity_id == entity_id)
    return query.order_by(Expense.date.desc()).all()


@router.post("/expenses", response_model=ExpenseResponse, status_code=status.HTTP_201_CREATED)
def add_expense(
    data: ExpenseCreate,
    current_user: User = Depends(require_permission("finance.manage")),
    db: Session = Depends(get_db),
):
    exp = Expense(
        id=str(uuid.uuid4()),
        entity_type=data.entity_type,
        entity_id=data.entity_id,
        category=data.category,
        description=data.description or "",
        amount=data.amount,
        date=data.date,
    )
    db.add(exp)
    db.commit()
    db.refresh(exp)
    return exp


@router.delete("/expenses/{id}", response_model=dict)
def delete_expense(
    id: str,
    current_user: User = Depends(require_permission("finance.manage")),
    db: Session = Depends(get_db),
):
    exp = db.query(Expense).filter(Expense.id == id).first()
    if not exp:
        raise HTTPException(status_code=404, detail="Expense not found")
    db.delete(exp)
    db.commit()
    return {"detail": "Expense deleted"}

