-- 演练环境初始化：建立试运行库与生产库，并启用 pgvector 扩展。
CREATE DATABASE claw2918_trial;
CREATE DATABASE claw2918_prod;

\connect claw2918_trial
CREATE EXTENSION IF NOT EXISTS vector;

\connect claw2918_prod
CREATE EXTENSION IF NOT EXISTS vector;
