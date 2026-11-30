import os
import sys

# api/ 폴더의 상위 폴더(프로젝트 루트)를 모듈 검색 경로에 추가
ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app import app  # noqa: E402, F401