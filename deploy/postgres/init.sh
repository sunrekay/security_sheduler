#!/bin/sh
# Роль приложения — не суперпользователь: иначе RLS не действует. CREATEDB нужен тестам (база на xdist-воркер).
set -eu
psql -v ON_ERROR_STOP=1 -U postgres -d postgres <<SQL
CREATE ROLE shifts_app LOGIN CREATEDB PASSWORD '${APP_PASSWORD}';
CREATE DATABASE shifts OWNER shifts_app;
SQL
psql -v ON_ERROR_STOP=1 -U postgres -d shifts -c "CREATE EXTENSION IF NOT EXISTS btree_gist;"
