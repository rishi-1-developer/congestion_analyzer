#!/usr/bin/env bash
set -euo pipefail

DOCKERHUB_USER="${DOCKERHUB_USER:-}"  # required
IMAGE_NAME="${IMAGE_NAME:-map-bst-route}"
TAG="${TAG:-latest}"
PLATFORM="${PLATFORM:-}"

if [[ -z "${DOCKERHUB_USER}" ]]; then
  echo "ERROR: DOCKERHUB_USER is required (your Docker Hub username or org)." >&2
  echo "Example: DOCKERHUB_USER=myuser TAG=v1.0.0 ./scripts/docker-build.sh" >&2
  exit 1
fi

IMAGE_REF="${DOCKERHUB_USER}/${IMAGE_NAME}:${TAG}"

if [[ -n "${PLATFORM}" ]]; then
  docker build --platform "${PLATFORM}" -t "${IMAGE_REF}" .
else
  docker build -t "${IMAGE_REF}" .
fi

echo "Built: ${IMAGE_REF}"
