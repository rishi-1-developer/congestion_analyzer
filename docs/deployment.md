# Deployment Documentation

This document covers the process for building, configuring, and deploying the application using Docker.

[<-- Back to main readme](../readme.md)

---

## 1. Docker Build Process

The application is containerized using a multi-stage `Dockerfile`.

-   **Stage 1: `frontend-build`**
    -   Uses a `node:20-alpine` base image.
    -   Copies over the `frontend` source code.
    -   Installs npm dependencies (`npm install`).
    -   Builds the static React application (`npm run build`).
    -   The resulting static assets are stored in `/frontend/dist`.

-   **Stage 2: `runtime`**
    -   Uses a `python:3.11-slim` base image for a smaller final image size.
    -   Installs Python dependencies from `requirements.txt`.
    -   Copies the FastAPI backend code (`main.py`, `index.html`).
    -   Copies the built frontend assets from the `frontend-build` stage into `./frontend/dist`.
    -   Exposes port `8000` and starts the application using `uvicorn`.

This approach ensures that the final production image does not contain any Node.js build dependencies, keeping it lean and secure.

---

## 2. Configuration

Configuration is managed entirely through **environment variables**, which are documented in the `.env.example` file.

### Required

-   `GOOGLE_API_KEY`: Your Google Maps API key for backend services (Directions, Places).
-   `GOOGLE_MAPS_JS_KEY`: Your Google Maps JavaScript API key for the frontend client. Can be the same as the backend key.

### Optional (Authentication)

-   `KEYCLOAK_URL`: The base URL of your Keycloak instance (e.g., `https://my-keycloak.com/auth`).
-   `KEYCLOAK_REALM`: The Keycloak realm name.
-   `KEYCLOAK_CLIENT_ID`: The client ID configured in Keycloak for this application.

### Docker-Specific

-   `DB_PATH`: The path *inside the container* where the SQLite database file is stored. The `docker-compose.yml` file maps this to a local volume (`./app.db:/data/app.db`).

---

## 3. Building and Pushing the Image

Helper scripts are provided in the `/scripts` directory to standardize the build and push process.

### Prerequisites

-   You must be logged into Docker Hub:
    ```sh
    docker login
    ```

### Building the Image

The `docker-build.sh` script builds and tags the image for Docker Hub.

-   **Usage**:
    ```sh
    DOCKERHUB_USER=<your_username> TAG=<version> ./scripts/docker-build.sh
    ```
-   **Example**:
    ```sh
    DOCKERHUB_USER=my-org TAG=v1.2.0 ./scripts/docker-build.sh
    ```
    This will build the image and tag it as `my-org/map-bst-route:v1.2.0`.

### Pushing the Image

The `docker-push.sh` script builds the image and then pushes it to Docker Hub.

-   **Usage**:
    ```sh
    DOCKERHUB_USER=<your_username> TAG=<version> ./scripts/docker-push.sh
    ```
-   **Behavior**:
    -   It builds and pushes the specified tag (e.g., `my-org/map-bst-route:v1.2.0`).
    -   If the tag is not `latest`, it will also automatically tag the same image as `latest` and push it. To disable this, set `ALSO_TAG_LATEST=0`.

### Cross-Platform Builds

For building for a specific architecture (e.g., on an Apple Silicon Mac for a Linux/amd64 server), use the `PLATFORM` variable.

```sh
DOCKERHUB_USER=my-org TAG=v1.2.0 PLATFORM=linux/amd64 ./scripts/docker-push.sh
```
