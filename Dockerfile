# Created by: Mustafa Can Caliskan, Jun 2026
# Description: Single image for all tactical nodes, the SHM control plane and the
#              fault injector. Bundles iproute2 so the network-degrade (netem)
#              Class-A fault can be applied inside the containers.

FROM python:3.11-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends iproute2 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml ./
COPY common ./common
COPY nodes ./nodes
COPY shm ./shm
COPY faultinjector ./faultinjector
COPY demo ./demo
COPY playbooks ./playbooks
COPY cyclonedds.xml ./cyclonedds.xml

RUN pip install --no-cache-dir .

# Ansible collection for the actuator's remediation playbooks. community.docker
# drives the Docker daemon via the Python SDK over the mounted socket, so no
# docker CLI is needed inside the container.
RUN ansible-galaxy collection install community.docker \
    -p /usr/share/ansible/collections

ENV CYCLONEDDS_URI=file:///app/cyclonedds.xml \
    PYTHONUNBUFFERED=1

# Default command is overridden per service in docker-compose.yaml.
CMD ["python", "-m", "shm.detector"]
