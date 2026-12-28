class LoanDesk:
    def __init__(self):
        self.loans = []

    def checkout(self, isbn, member_id, day):
        self.loans.append({"isbn": isbn, "member": member_id, "day": day, "returned": False})

    def return_book(self, isbn, member_id):
        for loan in self.loans:
            if loan["isbn"] == isbn and loan["member"] == member_id and not loan["returned"]:
                loan["returned"] = True
                return True
        return False

    def overdue(self, today, limit=14):
        return [l for l in self.loans if not l["returned"] and today - l["day"] > limit]
