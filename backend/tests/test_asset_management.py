import json
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException

from app import main


class AssetManagementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.original_db = main.DB_PATH
        self.original_media_root = main.MEDIA_ROOT
        self.original_playback = main.playback
        main.DB_PATH = self.root / "assets.db"
        main.MEDIA_ROOT = self.root / "media"
        main.MEDIA_ROOT.mkdir()
        main.playback = main.Playback()
        main.init_db()
        self.asset_id = "asset-1"
        self.media_file = main.MEDIA_ROOT / "clip.mp4"
        self.media_file.write_bytes(b"pre-produced video")
        with main.db() as conn:
            conn.execute(
                """INSERT INTO assets
                   (id,title,asset_type,path,tags,duration,enabled,created_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (self.asset_id, "Original title", "interaction", str(self.media_file),
                 json.dumps(["chat"]), 12.0, 1, 1.0),
            )

    def tearDown(self):
        main.DB_PATH = self.original_db
        main.MEDIA_ROOT = self.original_media_root
        main.playback = self.original_playback
        self.temp.cleanup()

    def test_list_assets_hides_disabled_unless_requested(self):
        with main.db() as conn:
            conn.execute("UPDATE assets SET enabled=0 WHERE id=?", (self.asset_id,))

        self.assertEqual(main.assets(), [])
        listed = main.assets(include_disabled=True)
        self.assertEqual([item["id"] for item in listed], [self.asset_id])
        self.assertFalse(listed[0]["enabled"])

    def test_patch_normalizes_title_and_deduplicates_tags(self):
        result = main.update_asset(
            self.asset_id,
            main.AssetPatch(title="  Updated title  ", tags=[" chat ", "vip", "chat"]),
        )

        self.assertEqual(result["title"], "Updated title")
        self.assertEqual(result["tags"], ["chat", "vip"])

    def test_patch_rejects_empty_and_null_payloads(self):
        with self.assertRaises(HTTPException) as empty:
            main.update_asset(self.asset_id, main.AssetPatch())
        self.assertEqual(empty.exception.status_code, 400)

        with self.assertRaises(HTTPException) as null_value:
            main.update_asset(self.asset_id, main.AssetPatch(title=None))
        self.assertEqual(null_value.exception.status_code, 422)

    def test_patch_rejects_blank_title(self):
        with self.assertRaises(HTTPException) as raised:
            main.update_asset(self.asset_id, main.AssetPatch(title="   "))
        self.assertEqual(raised.exception.status_code, 422)

    def test_patch_rejects_asset_referenced_by_active_playback(self):
        main.playback.current = {"asset_id": self.asset_id, "title": "Original title"}

        with self.assertRaises(HTTPException) as raised:
            main.update_asset(self.asset_id, main.AssetPatch(title="Changed"))
        self.assertEqual(raised.exception.status_code, 409)

    def test_patch_rejects_asset_referenced_by_persisted_queue(self):
        item = {"id": "queued-1", "asset_id": self.asset_id, "path": str(self.media_file)}
        with main.db() as conn:
            conn.execute(
                "INSERT INTO playback_queue(id,priority,sequence,item_json) VALUES(?,?,?,?)",
                ("queued-1", 1, 1, json.dumps(item)),
            )

        with self.assertRaises(HTTPException) as raised:
            main.update_asset(self.asset_id, main.AssetPatch(enabled=False))
        self.assertEqual(raised.exception.status_code, 409)

    def test_delete_removes_only_catalog_record_not_media_file(self):
        result = main.delete_asset(self.asset_id)

        self.assertEqual(result, {
            "deleted": True, "id": self.asset_id, "file_deleted": False
        })
        self.assertTrue(self.media_file.is_file())
        self.assertEqual(main.assets(include_disabled=True), [])

    def test_delete_rejects_asset_awaiting_resume(self):
        main.playback.resume_stack.append({"asset_id": self.asset_id})

        with self.assertRaises(HTTPException) as raised:
            main.delete_asset(self.asset_id)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertTrue(self.media_file.is_file())


if __name__ == "__main__":
    unittest.main()
