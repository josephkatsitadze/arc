-- 0011: hot cues placed automatically from the structure analysis.
-- auto = 1 until you move, rename or recolour the cue; then it is yours and "redo" leaves it alone.
ALTER TABLE hot_cues ADD COLUMN auto INTEGER NOT NULL DEFAULT 0;
ALTER TABLE hot_cues ADD COLUMN note TEXT;   -- why it was placed there
