ALTER TABLE ai_image_batches ADD COLUMN review_revision INTEGER NOT NULL DEFAULT 0;
ALTER TABLE ai_image_assets ADD COLUMN uploaded_etag TEXT;
ALTER TABLE ai_image_assets ADD COLUMN content_version INTEGER NOT NULL DEFAULT 1;

CREATE TRIGGER ai_review_asset_insert AFTER INSERT ON ai_image_assets
BEGIN
  UPDATE ai_image_batches SET review_revision = review_revision + 1 WHERE batch_uid = NEW.batch_uid;
END;

CREATE TRIGGER ai_review_asset_update AFTER UPDATE ON ai_image_assets
WHEN NEW.status IS NOT OLD.status OR NEW.object_key IS NOT OLD.object_key
  OR (NEW.uploaded_etag IS NOT OLD.uploaded_etag AND (OLD.uploaded_etag IS NOT NULL OR NEW.uploaded_etag = ''))
  OR NEW.content_hash IS NOT OLD.content_hash OR NEW.meta_json IS NOT OLD.meta_json
  OR NEW.prompt_text IS NOT OLD.prompt_text OR NEW.prompt_template_version_id IS NOT OLD.prompt_template_version_id
BEGIN
  UPDATE ai_image_batches SET review_revision = review_revision + 1 WHERE batch_uid = NEW.batch_uid;
END;

CREATE TRIGGER ai_review_asset_delete AFTER DELETE ON ai_image_assets
BEGIN
  UPDATE ai_image_batches SET review_revision = review_revision + 1 WHERE batch_uid = OLD.batch_uid;
END;

CREATE TRIGGER ai_review_style_insert AFTER INSERT ON ai_image_styles
BEGIN
  UPDATE ai_image_batches SET review_revision = review_revision + 1 WHERE batch_uid = NEW.batch_uid;
END;

CREATE TRIGGER ai_review_style_update AFTER UPDATE ON ai_image_styles
WHEN (NEW.status = 'skipped') IS NOT (OLD.status = 'skipped') OR NEW.skc_code IS NOT OLD.skc_code
  OR NEW.category IS NOT OLD.category OR NEW.gender IS NOT OLD.gender OR NEW.source_summary_json IS NOT OLD.source_summary_json
BEGIN
  UPDATE ai_image_batches SET review_revision = review_revision + 1 WHERE batch_uid = NEW.batch_uid;
END;

CREATE TRIGGER ai_asset_version_history BEFORE UPDATE OF content_version ON ai_image_assets
WHEN NEW.content_version > OLD.content_version
BEGIN
  INSERT INTO approval_events (batch_uid, style_id, asset_uid, event_type, actor, payload_json, created_at)
  VALUES (OLD.batch_uid, OLD.style_id, OLD.asset_uid, 'asset.content_version_replaced', 'system:sync',
          json_object('previous_version', OLD.content_version, 'previous_object_key', OLD.object_key,
                      'previous_content_hash', OLD.content_hash, 'previous_decision', OLD.status, 'version', NEW.content_version),
          NEW.updated_at);
END;
