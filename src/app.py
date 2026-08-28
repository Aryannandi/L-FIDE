from pathlib import Path
import shutil

from fastapi import FastAPI, UploadFile, File, HTTPException

from src.engine import analyze_file


app = FastAPI(
    title="L-FDIE",
    description="Lightweight Forensic Document and Image Examination Engine",
    version="1.0.0"
)


@app.get("/")
def root():
    return {
        "message": "L-FDIE API is running"
    }


@app.get("/health")
def health_check():
    return {
        "status": "healthy"
    }


@app.post("/analyze")
async def analyze(
    file: UploadFile = File(...)
):
    try:
        temp_dir = Path("temp")
        temp_dir.mkdir(exist_ok=True)

        if not file.filename:
            raise HTTPException(
                status_code=400,
                detail="Uploaded file has no filename"
            )

        file_path = temp_dir / file.filename

        with file_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        result = analyze_file(str(file_path))

        return {
            "filename": file.filename,
            "result": result
        }

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=str(error)
        )