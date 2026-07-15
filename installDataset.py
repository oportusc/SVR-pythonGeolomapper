from roboflow import Roboflow
rf = Roboflow(api_key="y8jfV5BwjbjgIDafitUl")
project = rf.workspace("marcelo-molina").project("poleperfil")
version = project.version(2)
dataset = version.download("yolo26")
                