from fastapi import FastAPI
from app.routes import ai_restock

app = FastAPI(title="Pasaley POS API")
app.include_router(ai_restock.router)
