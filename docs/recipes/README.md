# Recipes

Instructions for swapping a default piece of the stack inside a POC repo. They do not change the template.

**Rule: default stack first. A recipe is used only when `poc/poc_brief.md` records why.**
No Docker in the default setup.

| Recipe | Use when |
|--------|----------|
| [mongodb.md](mongodb.md) | The scope or the client's stack names MongoDB (for example Atlas), or the POC becomes a pilot on it |
| [vector-db.md](vector-db.md) | A chat/search POC needs vector search. Default is pgvector; Qdrant or Pinecone only if named |

Add a recipe only when a real POC needs it (MySQL, another frontend, Azure instead of AWS, and so on).
