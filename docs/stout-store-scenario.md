# The running scenario: Stout Store

**Stout Store** is a made-up online shop that sells Stout-themed merchandise ("When in doubt, go
Stout!"). All semester, students build the **AI agents that run its customer support and
operations**, one business problem per lab. The store is introduced from scratch in week 1, so
no earlier course is assumed beyond the AWS architecture skills listed in `course.yaml`
(`audience`).

## The store

**Products** (six to start, each with name, price, inventory count, image):
- Stout T-Shirt
- Blue Devil Mug
- Cloud Lab Notebook
- Stout Cap
- USB drive
- Headphones

**Data the agents work with:**
- **Customers:** name, email, order history.
- **Orders:** id, customer, items, total in cents, status (placed, shipped, delivered,
  returned). Checkout is simulated; there is no real payment.
- **Returns and refunds:** return requests, refund amounts, and an approval status.
- **Product reviews:** customer text. This is untrusted input that agents read.
- **Policies:** the return policy, shipping times, and an FAQ. Agents retrieve these.
- **Store health:** a `/health` endpoint, plus the store's alarms and recent alerts.

## Two versions of the store

- **Offline and in CI:** a simulated Stout Store API in Python with realistic seed data. It needs
  no AWS account and costs nothing.
- **Live labs:** a tiny serverless Stout Store defined as code: API Gateway, Lambda and DynamoDB
  in one stack, with the same seed data. It costs pennies and is deleted at the end of each lab,
  and the deletion is verified.

## The business problems the agents solve, one per module (a suggestion for the architect)

- **Support agent.** Answers "Where is my order?" and "Is the Stout Cap back in stock?" by calling
  the store's tools.
- **Tools.** The store's API is exposed as MCP tools such as `get_order`, `check_inventory`,
  `start_return` and `issue_refund`.
- **Retrieval.** Answers questions from the product catalog and the return policy.
- **Evaluation.** A test set built from realistic customer tickets: did the agent pick the right
  tool, and refund the right amount?
- **Security.** A prompt injection hidden in a **product review** tries to make the agent issue a
  refund. A web application firewall (WAF) can block SQL injection in a URL, but it cannot see an
  instruction inside data the agent reads.
- **Human approval.** Refunds over a set amount wait for a manager's approval.
- **Multi-agent.** The support agent hands off to an operations agent. The operations agent
  reads the store's health checks and alerts and triages an outage: "The store is down. What
  happened?"
- **Deploy.** The agents go live on AgentCore next to the serverless store.
- **Capstone.** A different business, chosen by the student, to show the skills transfer beyond
  Stout Store.

## Lab style

Each lab:
- opens with a business story ("Black Friday is coming…", "Your manager wants this fixed before
  the sale");
- uses numbered sections (`00 What you will build`, `01 …`), with a "What you will build" table of
  components and their roles;
- has **checkpoints** after key steps;
- states its cost up front;
- has a **cleanup** section with exact steps;
- has a **troubleshooting** table (symptom, then what to check);
- lists **official references**;
- ends with a **submission** list.

Write in plain, direct prose. End with "When in doubt, go Stout!"

## Every lab starts from a checkpoint

Each module ships a starter: the previous module's finished agent, and the store in the right
state. A student who struggled one week can still start the next. Any format (10-week, workshop)
can begin at any module.
