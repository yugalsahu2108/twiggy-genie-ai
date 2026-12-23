from fastapi import FastAPI


app= FastAPI(
    title="Twiggy Genie API",
    description="AI-powered food ordering platform with MCP integration",
    version="1.0.0",
)



@app.get("/health")
async def health_check():
    return{
        "status": "healthy",
        "service": "Twiggy Genie API",
        "version": app.version,
    }