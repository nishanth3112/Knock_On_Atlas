-- When a run first paused for a reviewer: its brief was ready, so start -> paused_at
-- is the machine's time even when the approval comes hours later.
ALTER TABLE analyses ADD COLUMN paused_at timestamptz;
