import os
from pathlib import Path
import logging

# Configure terminal logging
logging.basicConfig(level=logging.INFO, format='[%(asctime)s] : %(message)s')

project_name = "l-fdie-engine"

# Define the exact enterprise architecture
list_of_files = [
    f"{project_name}/src/__init__.py",
    f"{project_name}/src/app.py",
    f"{project_name}/src/config.py",
    f"{project_name}/src/engine.py",
    f"{project_name}/src/processors/__init__.py",
    f"{project_name}/src/processors/ela.py",
    f"{project_name}/src/processors/spatial.py",
    f"{project_name}/src/processors/entropy.py",
    f"{project_name}/src/processors/video.py",
    f"{project_name}/tests/__init__.py",
    f"{project_name}/tests/test_engine.py",
    f"{project_name}/Dockerfile",
    f"{project_name}/requirements.txt",
    f"{project_name}/README.md",
    f"{project_name}/.gitignore",
]

for filepath in list_of_files:
    filepath = Path(filepath)
    filedir, filename = os.path.split(filepath)
    
    # 1. Create the directories if they don't exist
    if filedir != "":
        os.makedirs(filedir, exist_ok=True)
        logging.info(f"Creating directory: {filedir} for the file {filename}")
        
    # 2. Create the empty files
    if (not os.path.exists(filepath)) or (os.path.getsize(filepath) == 0):
        with open(filepath, "w") as f:
            pass
        logging.info(f"Creating empty file: {filepath}")
    else:
        logging.info(f"{filename} already exists. Skipping.")