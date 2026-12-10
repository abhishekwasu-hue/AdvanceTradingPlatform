"""AMW vision analyst (owner orders 14 and 15): the data AiAlgoDesk supplies to the private vision read (`supply`) and the host
re-proof job (`proof`). The method, prompt handling and drawing live only in the private package; nothing here places,
blocks or changes an order (ADR-0006) - the broker is used read-only (option chain, basket margin)."""
