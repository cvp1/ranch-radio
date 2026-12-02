### Fixed

- The IC-7300's scope stays blank after the radio is switched on while its server is running. The radio's USB port comes back before the radio is ready, and it ignored the "scope on" sent when the port opened; the server now sends it again when the radio first answers.
