-- Local Credit Lens demonstration account only. Run as an existing MySQL admin.
-- This does not change the root account or grant global privileges.
CREATE DATABASE IF NOT EXISTS credit_lens CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS 'credit_lens_app'@'127.0.0.1'
    IDENTIFIED WITH caching_sha2_password BY '';
CREATE USER IF NOT EXISTS 'credit_lens_app'@'localhost'
    IDENTIFIED WITH caching_sha2_password BY '';
ALTER USER 'credit_lens_app'@'127.0.0.1'
    IDENTIFIED WITH caching_sha2_password BY '';
ALTER USER 'credit_lens_app'@'localhost'
    IDENTIFIED WITH caching_sha2_password BY '';
GRANT ALL PRIVILEGES ON credit_lens.* TO 'credit_lens_app'@'127.0.0.1';
GRANT ALL PRIVILEGES ON credit_lens.* TO 'credit_lens_app'@'localhost';
FLUSH PRIVILEGES;
