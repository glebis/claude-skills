# Spec: import contacts from CSV

## Goal
A user uploads a CSV and its rows become contacts. Contacts that already exist are updated instead of duplicated.

## Existing system
- `contacts(id, account_id, email, name, phone, updated_at)` has a unique index on `(account_id, lower(email))`.
- The web server ends any request after 30 seconds.

## Behaviour
1. The user uploads a file of up to 50,000 rows and maps its columns to `email`, `name` and `phone`.
2. The upload request parses the file, writes the contacts and answers with a summary: created, updated, skipped.
3. Rows are written in batches of 500. A batch takes about 0.5 seconds.
4. For each row we look up a contact in the account whose email equals the row's email exactly, character for character. If there is one we update its name and phone, otherwise we insert a new contact.
5. Rows without a valid email are skipped and listed in the summary.
6. The whole import runs in one database transaction, so a failure leaves no partial result.
7. While it runs, the contact list shows the rows imported so far, and Cancel stops the import and keeps those rows.

## Undo
For 24 hours the summary page has an Undo button. It deletes every contact the import created or updated, which returns the account to its state before the import.

## Acceptance criteria
- Importing the same file twice creates no duplicates and reports no errors.
- A 50,000-row file imports successfully.
- After Undo, the account's contacts are the same as before the import.
