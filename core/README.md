# Core platform contracts

OWE Engineering owns the typed issue, observation, evidence and reader contracts, ticket aggregation, and the investigation service. The investigation service schedules a typed scope in durable memory, runs the bounded mapper in its background pool, and stores activity and results through the same adapter. It has no domain or external-service imports.
