"""Initialize the MySQL tables used by the local Eve application."""

from database import AssessmentStore


store = AssessmentStore()
store.create_tables()
print(store.status())
