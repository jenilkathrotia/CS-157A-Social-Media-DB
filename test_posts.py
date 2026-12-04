"""Posts feature check. Runs against a temporary database: python test_posts.py"""
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import seed_db
from app import MAX_POST_LENGTH, app

ROOT = Path(__file__).parent


def login(client, email="maya.chen@example.com", password=seed_db.SAMPLE_PASSWORD):
    return client.post("/login", data={"email": email, "password": password})


def main():
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, str(ROOT / "create_db.py")], cwd=tmp, check=True)
        db_path = Path(tmp) / "social.db"
        seed_conn = sqlite3.connect(db_path)
        seed_db.seed(seed_conn)
        seed_conn.close()
        app.config["DATABASE"] = db_path

        def scalar(sql, *args):
            conn = sqlite3.connect(db_path)
            try:
                return conn.execute(sql, args).fetchone()[0]
            finally:
                conn.close()

        client = app.test_client()

        # Login is required and checks the password.
        assert client.get("/").status_code == 302
        assert client.post("/posts", data={"content": "anon"}).status_code == 302
        assert scalar("SELECT COUNT(*) FROM Posts") == 15
        assert b"Incorrect" in login(client, password="wrong").data
        assert b"Incorrect" in login(client, email="nobody@example.com").data
        assert login(client).status_code == 302

        # Feed: own and accepted friends only. Nina (15) is pending, Sofia (5) is a stranger.
        page = client.get("/").get_data(as_text=True)
        assert "Sourdough attempt" in page
        assert "half marathon" in page
        assert "sci-fi" in page
        assert "pottery class" not in page
        assert "Terracotta" not in page
        assert "2 likes" in page

        # User page shows anyone's posts.
        assert "Terracotta" in client.get("/users/5/posts").get_data(as_text=True)
        assert client.get("/users/999/posts").status_code == 404

        # Likes and friendships are visible through dedicated views.
        likes_page = client.get("/posts/1/likes")
        assert likes_page.status_code == 200
        assert "jordan_reyes" in likes_page.get_data(as_text=True)
        assert "priya_nair" in likes_page.get_data(as_text=True)
        assert client.get("/posts/999/likes").status_code == 404
        friendships_page = client.get("/friendships").get_data(as_text=True)
        # Accepted friends are displayed.
        assert "jordan_reyes" in friendships_page
        assert "priya_nair" in friendships_page
        
        # Nina's pending request is displayed under received requests.
        assert "Received requests" in friendships_page
        assert "nina_petrova" in friendships_page
        
        # Nina is still pending, not accepted.
        assert scalar(
            """
            SELECT status
            FROM Friendships
            WHERE userID1 = 15 AND userID2 = 1
            """
        ) == 0


        # Comments and friends of friends are visible through profile views.
        comments_page = client.get("/posts/1/comments")
        assert comments_page.status_code == 200
        assert "Saving this for Friday" in comments_page.get_data(as_text=True)
        assert client.get("/posts/999/comments").status_code == 404
        assert client.post("/posts/1/comments", data={"content": "  Great post!  "}).status_code == 302
        assert scalar("SELECT content FROM Comments WHERE postID = 1 AND commentID = 16") == "Great post!"
        assert client.post("/posts/1/comments", data={"content": "   "}).status_code == 302
        assert scalar("SELECT COUNT(*) FROM Comments WHERE postID = 1") == 3
        friend_profile = client.get("/users/2/posts").get_data(as_text=True)
        assert "Friends of this user" in friend_profile

        # Likes can be toggled, but users cannot like their own posts.
        assert client.post("/posts/3/like").status_code == 302
        assert scalar("SELECT COUNT(*) FROM Likes WHERE postID = 3 AND userID = 1") == 1
        assert "Unlike" in client.get("/").get_data(as_text=True)
        assert client.post("/posts/3/like").status_code == 302
        assert scalar("SELECT COUNT(*) FROM Likes WHERE postID = 3 AND userID = 1") == 0
        assert client.post("/posts/1/like").status_code == 403
        assert client.post("/posts/999/like").status_code == 404

        # Create: stored, escaped, and validated.
        client.post("/posts", data={"content": "  <script>x</script>  "})
        assert scalar("SELECT content FROM Posts WHERE postID = 16") == "<script>x</script>"
        assert scalar("SELECT userID FROM Posts WHERE postID = 16") == 1
        assert "<script>x</script>" not in client.get("/").get_data(as_text=True)
        client.post("/posts", data={"content": "   "})
        client.post("/posts", data={"content": "x" * (MAX_POST_LENGTH + 1)})
        assert scalar("SELECT COUNT(*) FROM Posts") == 16

        # Edit: owner only, and invalid edits change nothing.
        client.post("/posts/16/edit", data={"content": "Edited"})
        assert scalar("SELECT content FROM Posts WHERE postID = 16") == "Edited"
        client.post("/posts/16/edit", data={"content": " "})
        assert scalar("SELECT content FROM Posts WHERE postID = 16") == "Edited"
        assert client.get("/posts/4/edit").status_code == 403
        assert client.post("/posts/4/edit", data={"content": "hacked"}).status_code == 403
        assert client.post("/posts/999/edit", data={"content": "x"}).status_code == 404
        assert "sci-fi" in scalar("SELECT content FROM Posts WHERE postID = 4")

        # Delete: owner only, and child comments and likes go with the post.
        assert client.post("/posts/4/delete").status_code == 403
        assert scalar("SELECT COUNT(*) FROM Posts WHERE postID = 4") == 1
        assert scalar("SELECT COUNT(*) FROM Comments WHERE postID = 1") == 3
        assert scalar("SELECT COUNT(*) FROM Likes WHERE postID = 1") == 2
        assert client.post("/posts/1/delete").status_code == 302
        assert scalar("SELECT COUNT(*) FROM Posts WHERE postID = 1") == 0
        assert scalar("SELECT COUNT(*) FROM Comments WHERE postID = 1") == 0
        assert scalar("SELECT COUNT(*) FROM Likes WHERE postID = 1") == 0

        # Logout ends the session.
        client.post("/logout")
        assert client.get("/").status_code == 302

    print("All posts checks passed.")


if __name__ == "__main__":
    main()
