# Atlas Team Stand-up Notes, July 2026

- Load test peaked at 1,800 orders per minute.
- Cause: a missing database index on the order lines table.
- Fix planned: add the index and repeat the load test in September.
