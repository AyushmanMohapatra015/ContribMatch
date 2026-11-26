-- Repository context is included in embedding input; invalidate dependent vectors.
CREATE TRIGGER repositories_vector_invalidate AFTER UPDATE ON repositories
WHEN new.language IS NOT old.language OR new.topics IS NOT old.topics
 OR new.description IS NOT old.description OR new.full_name IS NOT old.full_name BEGIN
 DELETE FROM issue_vectors WHERE rowid IN (SELECT id FROM issues WHERE repo_id=old.id);
 DELETE FROM issue_embeddings WHERE issue_id IN (SELECT id FROM issues WHERE repo_id=old.id);
END;
