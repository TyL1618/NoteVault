-- NoteVault 雲端同步用的資料表（Supabase → SQL Editor 貼上執行一次即可；可重複執行）
-- 與 WealthMatrix / VaultMe / WorkPulse 共用同一個 Supabase 專案與帳號，各自一張表。
-- 一個檔案一列：key = 'vault'（索引）或 'nb:<筆記本id>'（筆記本密文 base64）。內容全是密文，主密碼 / 金鑰從不上傳。

create table if not exists public.notevault (
  uid     text    not null,                 -- 使用者 id（auth.uid()）
  key     text    not null,
  payload text    not null,
  rev     integer not null default 1,       -- 版本號：寫入時比對（UPDATE ... WHERE rev = 我讀到的），防止兩台同時存檔互相覆蓋
  updated text,
  primary key (uid, key)
);

alter table public.notevault enable row level security;   -- RLS 必須開著

drop policy if exists "notevault own rows" on public.notevault;
create policy "notevault own rows" on public.notevault
  for all
  using      (auth.uid()::text = uid)
  with check (auth.uid()::text = uid);

-- 提醒：請維持「關閉匿名註冊 / 關閉公開註冊」，只有你自己的帳號能登入。
