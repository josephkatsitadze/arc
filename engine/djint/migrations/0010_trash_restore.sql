-- 0010: where a removed duplicate went in the Trash, so it can be restored from the app
ALTER TABLE trash_log ADD COLUMN trash_path TEXT;
ALTER TABLE trash_log ADD COLUMN restored_at TEXT;
