--liquibase formatted sql

--changeset courser:060-quiz-import-titles
ALTER TABLE quiz_share_codes ADD COLUMN shared_title VARCHAR(255);

UPDATE quiz_share_codes code
SET shared_title = version.snapshot_json::jsonb ->> 'title'
FROM quiz_ranking_versions version
WHERE version.id = code.ranking_version_id;

ALTER TABLE quiz_share_codes ALTER COLUMN shared_title SET NOT NULL;

ALTER TABLE quizzes ADD COLUMN guest_import_source_title VARCHAR(255);
