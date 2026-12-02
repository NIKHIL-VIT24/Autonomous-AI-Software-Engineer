from fastapi import FastAPI

app = FastAPI(
    title="Autonomous AI Software Engineer",
    description="AI-powered software engineering assistant",
    version="0.1.0"
)


@app.get("/")
def home():
    return {
        "message": "Autonomous AI Software Engineer backend is running!",
        "status": "success"
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy"
    }