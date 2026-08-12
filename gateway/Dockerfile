# ---- Stage 1: build TypeScript ----
FROM node:20-slim AS builder
WORKDIR /build
COPY package*.json ./
RUN npm install
COPY tsconfig.json ./
COPY src ./src
RUN npm run build

# ---- Stage 2: runtime ----
FROM node:20-slim
ENV NODE_ENV=production
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY package*.json ./
# Chỉ cài dependencies runtime (bỏ devDependencies).
RUN npm install --omit=dev
COPY --from=builder /build/dist ./dist

RUN useradd --create-home --shell /bin/bash gwuser && chown -R gwuser:gwuser /app
USER gwuser

EXPOSE 8090
CMD ["node", "dist/index.js"]
