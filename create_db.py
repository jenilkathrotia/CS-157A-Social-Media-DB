import sqlite3

create_query = """
    DROP TABLE IF EXISTS Messages;
    DROP TABLE IF EXISTS Friendships;
    DROP TABLE IF EXISTS Likes;
    DROP TABLE IF EXISTS Comments;
    DROP TABLE IF EXISTS Posts;
    DROP TABLE IF EXISTS Users;
    
    CREATE TABLE Users (
        userID INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        email TEXT UNIQUE NOT NULL,
        password TEXT NOT NULL,
        bio TEXT NOT NULL DEFAULT '',
        joinDate DATE NOT NULL
    );
    
    CREATE TABLE Posts (
        postID INTEGER PRIMARY KEY AUTOINCREMENT,
        userID INTEGER NOT NULL,
        content BLOB NOT NULL,
        postDate DATE NOT NULL,
        FOREIGN KEY (userID) REFERENCES Users (userID) 
    );
    
    CREATE TABLE Comments (
        commentID INTEGER PRIMARY KEY AUTOINCREMENT,
        postID INTEGER NOT NULL,
        userID INTEGER NOT NULL,
        content TEXT NOT NULL,
        commentDate DATETIME NOT NULL,
        FOREIGN KEY (postID) REFERENCES Posts (postID),
        FOREIGN KEY (userID) REFERENCES Users (userID)
    );
    
    CREATE TABLE Likes (
        postID INTEGER NOT NULL,
        userID INTEGER NOT NULL,
        LikeDate DATETIME NOT NULL,
        PRIMARY KEY (postID, userID),
        FOREIGN KEY (postID) REFERENCES Posts (postID),
        FOREIGN KEY (userID) REFERENCES Users (userID)
    );
    
    CREATE TABLE Friendships (
        userID1 INTEGER NOT NULL,
        userID2 INTEGER NOT NULL,
        status INTEGER NOT NULL CHECK (status IN (0, 1)),
        friendshipDate DATE NOT NULL,
        PRIMARY KEY(userID1,userID2),
        FOREIGN KEY(userID1) REFERENCES Users(userID),
        FOREIGN KEY(userID2) REFERENCES Users(userID),
        CHECK (userID1 <> userID2)
    );

    CREATE UNIQUE INDEX unique_friendship_pair
    ON Friendships (
        CASE WHEN userID1 < userID2 THEN userID1 ELSE userID2 END,
        CASE WHEN userID1 < userID2 THEN userID2 ELSE userID1 END
    );
    
    CREATE TABLE Messages (
        messageID INTEGER PRIMARY KEY AUTOINCREMENT,
        senderID INTEGER NOT NULL,
        receiverID INTEGER NOT NULL,
        messageContent BLOB NOT NULL,
        sentDate DATE NOT NULL,
        FOREIGN KEY(senderID) REFERENCES Users(userID),
        FOREIGN KEY(receiverID) REFERENCES Users(userID),
        CHECK (senderID <> receiverID)
    );"""

with sqlite3.connect("social.db") as conn:
    cursor = conn.cursor()
    conn.execute("PRAGMA foreign_keys = ON")
    cursor.executescript(create_query)

