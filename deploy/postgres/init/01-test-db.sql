-- Separate database for integration tests, so pytest never touches dev data.
CREATE DATABASE warehouse_test OWNER warehouse;
