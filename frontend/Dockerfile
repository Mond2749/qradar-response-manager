FROM node:24-bookworm-slim
WORKDIR /srv/frontend
COPY package*.json ./
RUN npm ci --no-fund --no-audit && chown node:node node_modules
COPY . .
USER node
CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]
