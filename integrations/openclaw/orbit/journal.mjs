import { randomUUID } from "node:crypto";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";

export class Journal {
  constructor(stateDir, installation) {
    const folder = join(stateDir, "orbit");
    mkdirSync(folder, { recursive: true, mode: 0o700 });
    this.db = new DatabaseSync(join(folder, "claims.sqlite3"));
    this.db.exec(`
      PRAGMA foreign_keys = ON;
      CREATE TABLE IF NOT EXISTS claims (
        installation TEXT, event TEXT, conversation TEXT, turn TEXT, claim TEXT,
        running INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (installation, event)
      );
      CREATE TABLE IF NOT EXISTS callbacks (
        installation TEXT, event TEXT, callback TEXT, key TEXT,
        PRIMARY KEY (installation, event, callback),
        FOREIGN KEY (installation, event) REFERENCES claims ON DELETE CASCADE
      );
    `);
    this.installation = installation;
  }

  prepare(event, conversation, turn) {
    this.db.prepare("INSERT OR IGNORE INTO claims VALUES (?, ?, ?, ?, ?, 0)")
      .run(this.installation, event, conversation, turn, randomUUID());
    return this.db.prepare("SELECT * FROM claims WHERE installation = ? AND event = ?")
      .get(this.installation, event);
  }

  markRunning(event) {
    this.db.prepare("UPDATE claims SET running = 1 WHERE installation = ? AND event = ?")
      .run(this.installation, event);
  }

  recordCallback(event, callback) {
    this.db.prepare("INSERT OR IGNORE INTO callbacks VALUES (?, ?, ?, ?)")
      .run(this.installation, event, callback, randomUUID());
    return this.db.prepare("SELECT key FROM callbacks WHERE installation = ? AND event = ? AND callback = ?")
      .get(this.installation, event, callback).key;
  }

  pending() {
    return this.db.prepare("SELECT * FROM claims WHERE installation = ?").all(this.installation);
  }

  remove(event) {
    this.db.prepare("DELETE FROM claims WHERE installation = ? AND event = ?").run(this.installation, event);
  }
}
