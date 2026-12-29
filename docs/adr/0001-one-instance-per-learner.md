# One instance per learner, with access controlled by Tailscale

Kaiwa has no login and stores a single profile. To serve several people we run one process per learner, each with its own data directory and tailnet port, instead of adding accounts to the schema and every API route. Instances listen on loopback only and are published with Tailscale Serve, so the tailnet access rules are the only access control: a rule that is too broad exposes a learner's data. This suits a handful of people; beyond that, or for public access, Kaiwa would need real authentication.
