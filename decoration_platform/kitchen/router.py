class KitchenRouter:
    app_label = "kitchen"
    db_name = "kitchen"

    def db_for_read(self, model, **hints):
        return self.db_name if model._meta.app_label == self.app_label else None

    def db_for_write(self, model, **hints):
        return self.db_name if model._meta.app_label == self.app_label else None

    def allow_relation(self, obj1, obj2, **hints):
        if obj1._meta.app_label == self.app_label or obj2._meta.app_label == self.app_label:
            return obj1._meta.app_label == obj2._meta.app_label
        return None

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        if app_label == self.app_label:
            return db == self.db_name
        if db == self.db_name:
            return False
        return None
