from fastapi import FastAPI

from app.modules.audit.router import router as audit_router
from app.modules.auth.router import router as auth_router
from app.modules.gates.offline import router as offline_router
from app.modules.gates.router import router as gate_router
from app.modules.leases.router import router as lease_router
from app.modules.notifications.router import router as notification_router
from app.modules.occupancy.router import router as occupancy_router
from app.modules.onboarding.router import approvals_router, onboarding_router
from app.modules.ownership.router import router as ownership_router
from app.modules.property.router import router as property_router
from app.modules.rbac.router import router as rbac_router
from app.modules.residents.router import router as resident_router
from app.modules.society.router import router as society_router
from app.modules.vehicles.router import router as vehicle_router
from app.modules.visitors.router import router as visitor_router

app = FastAPI(
    title="Society Management Platform API",
    description="API for Society Management, Property Master Data, and Residents Master Data",
    version="1.0.0",
)

app.include_router(society_router)
app.include_router(property_router)
app.include_router(lease_router)
app.include_router(ownership_router)
app.include_router(resident_router)
app.include_router(vehicle_router)
app.include_router(occupancy_router)
app.include_router(auth_router)
app.include_router(audit_router)
app.include_router(rbac_router)
app.include_router(gate_router)
app.include_router(offline_router)
app.include_router(onboarding_router)
app.include_router(approvals_router)
app.include_router(notification_router)
app.include_router(visitor_router)


@app.get("/health")
def health_check():
    return {"status": "ok"}