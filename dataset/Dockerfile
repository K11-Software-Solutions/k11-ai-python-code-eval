# Trusted test image for the bundled dataset. Each task's tests are mounted read-only at /suite by collect.py.
FROM python:3.11-slim
RUN python -m pip install --no-cache-dir pytest==8.4.2 iniconfig==2.3.0 packaging==25.0 pluggy==1.6.0 pygments==2.20.0 \
    ruff==0.17.7 mypy==2.4.1 mypy_extensions==1.2.0 pathspec==1.1.1 typing_extensions==4.16.0 librt==0.17.0 ast_serialize==0.13.1
ENV PYTHONPATH=/case PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
WORKDIR /tmp
USER 65534:65534
