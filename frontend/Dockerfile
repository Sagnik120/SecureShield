FROM node:22-alpine AS build
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /src/dist /usr/share/nginx/html
ARG GIT_SHA=dev
ENV GIT_SHA=$GIT_SHA \
    PORT=8080 \
    API_URL=""
EXPOSE 8080
