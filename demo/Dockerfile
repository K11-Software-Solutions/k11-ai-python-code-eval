FROM python:3.11-slim
RUN python -m pip install --no-cache-dir pytest==8.4.2 iniconfig==2.3.0 packaging==25.0 pluggy==1.6.0 pygments==2.20.0
COPY test_units.py /suite/test_units.py
ENV PYTHONPATH=/case PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
WORKDIR /tmp
USER 65534:65534
