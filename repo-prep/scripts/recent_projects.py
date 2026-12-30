#!/usr/bin/env python3
"""Preview or update an existing marked GitHub profile block of active projects."""
import argparse
import base64
import json
import re
import subprocess
from pathlib import Path

START = "<!-- recent-releases:start -->"
END = "<!-- recent-releases:end -->"
QUERY = """query($owner:String!, $cursor:String) {
  user(login:$owner) {
    repositories(first:50, after:$cursor, ownerAffiliations:OWNER, privacy:PUBLIC,
                 orderBy:{field:PUSHED_AT,direction:DESC}) {
      pageInfo { hasNextPage endCursor }
      nodes { name description url isFork isArchived
        defaultBranchRef { target { ... on Commit {
          history(first:15) { nodes { committedDate messageHeadline } }
        } } }
        releases(first:10,orderBy:{field:CREATED_AT,direction:DESC}) {
          nodes { name publishedAt tagName url isDraft isPrerelease }
        }
      }
    }
  }
}"""
IGNORE = re.compile(
    r"^(personalize readme|link confide products near the top|add (github sponsors|ko-fi funding)"
    r"|daily:|weekly:|refresh profile|show one recent release|show recently active projects"
    r"|update personal repository publishing standard|refresh author( and|/| )|update readme with quote)",
    re.I,
)

def gh(*args, payload=None):
    raw = subprocess.check_output(["gh", "api", *args],
        input=None if payload is None else json.dumps(payload).encode())
    return json.loads(raw)

def repos(owner):
    cursor = None
    seen = set()
    while True:
        params = ["graphql", "-f", "query=" + QUERY, "-F", "owner=" + owner]
        if cursor:
            params += ["-F", "cursor=" + cursor]
        data = gh(*params)["data"]["user"]["repositories"]
        for repo in data["nodes"]:
            if repo["name"] not in seen:
                seen.add(repo["name"])
                yield repo
        if not data["pageInfo"]["hasNextPage"]:
            break
        cursor = data["pageInfo"]["endCursor"]

def one_line(value):
    return " ".join((value or "").split()).replace("[", "\\[").replace("]", "\\]")

def render(owner, nodes, old="", count=12):
    # Reuse the author's edited project titles and descriptions, not old dates.
    curated = {}
    pattern = r"^- \d{4}-\d{2}-\d{2} · \[([^\]]+)\]\(https://github\.com/" + re.escape(owner) + r"/([^/)]+)\) — ([^\n]+?)(?: · \[|$)"
    for title, name, desc in re.findall(pattern, old, re.M):
        curated[name] = (title, desc)
    active = {}
    for repo in nodes:
        name = repo["name"]
        if name == owner or repo["isFork"] or repo["isArchived"]:
            continue
        history = ((repo.get("defaultBranchRef") or {}).get("target") or {}).get("history",{}).get("nodes",[])
        commits = [c["committedDate"] for c in history if not IGNORE.search(c["messageHeadline"])]
        releases = sorted((r for r in repo["releases"]["nodes"] if r["publishedAt"] and not r["isDraft"]),
                          key=lambda r:r["publishedAt"],reverse=True)
        dates = commits[:1] + [r["publishedAt"] for r in releases[:1]]
        if not dates:
            continue
        active[name] = (max(dates), repo, releases)
    lines = [START]
    for date, repo, releases in sorted(active.values(),key=lambda x:(x[0],x[1]["name"]),reverse=True)[:count]:
        name=repo["name"]
        title,desc=curated.get(name,(one_line(name),one_line(repo["description"])[:145]))
        line=f"- {date[:10]} · [{title}]({repo['url']})"
        if desc:
            line+=" — "+desc
        if releases:
            latest=releases[0]
            # One project row; if a separately packaged evaluation is most recent,
            # include the scanner release in the same row, never a second project.
            if latest["tagName"].startswith("evals-"):
                base=next((r for r in releases if r["tagName"].startswith("v")),None)
                if base:
                    line+=f" · [{'preview ' if base['isPrerelease'] else ''}{base['tagName']}]({base['url']})"
                line+=f" · [evals]({latest['url']})"
            elif latest["publishedAt"][:10]>=date[:10]:
                line+=f" · [{'preview ' if latest['isPrerelease'] else ''}{latest['tagName']}]({latest['url']})"
        lines.append(line)
    return "\n".join(lines+[END])

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner",required=True)
    parser.add_argument("--count",type=int,default=12)
    parser.add_argument("--apply",action="store_true",help="Update the authenticated owner's public profile README.")
    args=parser.parse_args()
    if not 1<=args.count<=30:
        parser.error("count must be 1..30")
    if not re.fullmatch(r"[a-zA-Z0-9-]+",args.owner):
        parser.error("invalid owner")
    repo=f"repos/{args.owner}/{args.owner}"
    profile=gh(repo)
    if profile["private"]:
        raise SystemExit("Profile repository is private; stopping.")
    file=gh(repo+"/readme")
    old=base64.b64decode(file["content"]).decode("utf-8")
    if old.count(START)!=1 or old.count(END)!=1 or old.index(START)>old.index(END):
        raise SystemExit("Expected exactly one existing marked profile block; edit placement explicitly first.")
    block=render(args.owner,repos(args.owner),old,args.count)
    print(block)
    if not args.apply:
        return
    if gh("user")["login"].lower()!=args.owner.lower():
        raise SystemExit("Authenticated GitHub user is not the profile owner.")
    new=old[:old.index(START)]+block+old[old.index(END)+len(END):]
    if new==old:
        print("Already current.")
        return
    payload={"message":"Refresh profile's recently active projects",
             "content":base64.b64encode(new.encode()).decode(),"sha":file["sha"]}
    reply=gh("--method","PUT",repo+"/contents/"+file["path"],"--input","-",payload=payload)
    found=gh(repo+"/readme")
    if base64.b64decode(found["content"]).decode()!=new:
        raise SystemExit("Published README differs; inspect the remote.")
    print("Verified",reply["commit"]["sha"])

if __name__=="__main__":
    main()
