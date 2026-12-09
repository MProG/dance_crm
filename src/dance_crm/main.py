from fastapi import FastAPI

app = FastAPI(title="Dance CRM")


@app.get("/root")
async def root() -> dict[str, str]:
    return {"message": "hello"}
