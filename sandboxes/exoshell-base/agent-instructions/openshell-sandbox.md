# OpenShell sandbox

You run inside an OpenShell sandbox as the `sandbox` user. The policy is set from
the host and is not readable here. The user can show it with
`openshell policy get SANDBOX --full`, and denied requests with
`openshell logs SANDBOX --source sandbox`.

Network access is default-deny. If access is necessary, ask the user to update
the policy — report binary, host, port, and command.

The user can approve the rule in `openshell term` or add an overlay with
`exoshell policy apply`. Only `network_policies` can be allowed at runtime.
