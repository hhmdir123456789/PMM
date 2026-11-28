import sqlite3

conn = sqlite3.connect("pmm.db")
c = conn.cursor()

try:
    c.execute("ALTER TABLE agent_pack DROP COLUMN target_agent")
    c.execute("ALTER TABLE pack_registry DROP COLUMN target_agent")
    print("✅ 历史字段清理完毕")
except sqlite3.OperationalError:
    print("字段已干净，跳过")

try:
    c.execute("ALTER TABLE person_subject DROP COLUMN to_agent_uid")
    c.execute("ALTER TABLE person_subject DROP COLUMN target_agent")
except sqlite3.OperationalError:
    pass

conn.commit()
conn.close()
print("✅ 数据库净化完成！")