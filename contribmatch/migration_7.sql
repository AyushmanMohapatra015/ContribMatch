ALTER TABLE contributions ADD COLUMN next_step TEXT NOT NULL DEFAULT '' CHECK(length(next_step)<=1000);
