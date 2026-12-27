# Spec: "Copy link" button on an article

## Goal
A reader can copy the public address of the article they are reading.

## Existing system
- Every published article has a permanent address in `<link rel="canonical">`. Drafts have no public page.
- The site is served over HTTPS only and supports the last two versions of Chrome, Edge, Firefox and Safari.
- The site already has a toast component that is announced to screen readers.

## Behaviour
- A button labelled "Copy link" sits next to the article title. It is a normal `<button>` that works with the keyboard.
- On click it calls `navigator.clipboard.writeText` with the canonical address.
- If that succeeds, a toast says "Link copied".
- If it is rejected, a toast says "Couldn't copy the link" and shows the address as selectable text.
- Clicking again repeats the action. A new toast replaces the old one.

## Out of scope
Share menus, short links, tracking, and links to a section of an article.

## Acceptance criteria
- After a successful click, the clipboard holds exactly the canonical address, without the query string of the current page.
- When clipboard access is blocked, the reader sees the address and can select it.
