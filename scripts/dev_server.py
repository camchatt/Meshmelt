"""Run the converter UI locally from this standalone source directory."""
from pathlib import Path
import os
ROOT=Path(__file__).resolve().parents[1]
os.environ.setdefault('MESH_TO_CAD_RESOURCE_ROOT',str(ROOT))
os.environ.setdefault('MESH_TO_CAD_DATA_DIR',str(ROOT/'data'))
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from converter_app.mesh_routes import router
import uvicorn

app=FastAPI()
app.include_router(router,prefix='/api')
app.mount('/',StaticFiles(directory=ROOT/'frontend/dist',html=True),name='ui')
if __name__=='__main__':uvicorn.run(app,host='127.0.0.1',port=50631,access_log=False)
