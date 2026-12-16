from fastapi import FastAPI

from dance_crm.routers import meta

app = FastAPI(title="Dance CRM")
app.include_router(meta.router)
