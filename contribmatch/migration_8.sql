ALTER TABLE contributions ADD COLUMN submission_url TEXT CHECK(submission_url IS NULL OR length(submission_url)<=2048);
