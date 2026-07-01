FROM nginx:1.27-alpine

COPY services/web/nginx.conf /etc/nginx/conf.d/default.conf
COPY services/web/static /usr/share/nginx/html

EXPOSE 80
