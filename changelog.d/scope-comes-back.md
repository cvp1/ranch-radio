### Fixed

- An Icom radio that stops sending its spectrum while still answering is asked for it again, after 30 s and then less and less often (at most every 10 minutes). It was asked only when the port opened or the radio had gone silent, so the scope could stay empty until a restart. Never while a transmission is on the air.
