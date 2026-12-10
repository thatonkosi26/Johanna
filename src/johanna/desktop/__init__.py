"""Desktop shell: Johanna as a desktop window (Microsoft Edge in app mode) over the local backend.

The desktop window is the same authenticated web application served by the local backend; the
shell adds no privileges and bypasses nothing (sign-in, roles and CSRF still apply). It starts
the backend in its own console if it is not already answering, then opens a chromeless Edge
window with a dedicated profile under the per-user application data directory. It never starts
schedulers, never enables execution and changes no configuration."""
