# ip-plan (Rust P0, M_Bot rust/)
Pure CIDR subnet-allocation decision: validate RFC1918 VCN CIDR (prefix 16-28),
existing subnets (inside VCN, non-overlapping, network addresses), allocate
lowest aligned free subnet (prefix up to /30). No I/O, no cloud calls, no
execution; caller enforces. IPv4 only. Zero dependencies, MIT.
CLI: `cargo run --example cli -- 10.0.0.0/16 24 10.0.0.0/24`
-> `allocate allocated_first_fit 10.0.1.0/24 254`
