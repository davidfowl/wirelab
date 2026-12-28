"""Worker isolation, rollback and invalid sample controls."""
from unittest.mock import patch
from bench.scale.rattle_watches import model


if __name__ == "__main__":
    with patch.object(model, "__file__", __file__):
        model.check("normal", "Date")
        model.check("rollback", "Date", ('errors = {"wrong second"}',))
        model.check("invalid", "Date", ('errors = {"wrong second"}',))
        model.check("share", "Date", ('errors = {"other worker"}',))
