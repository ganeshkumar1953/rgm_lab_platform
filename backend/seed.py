"""Seed initial sample users and 2 standard-library ML experiments."""

import os

from sqlalchemy.orm import Session

from auth import hash_password
from models import Experiment, User

# Seed admin and default faculty accounts; students are imported via import_students.py
SEED_USERS = [
    {
        "name": "System Admin",
        "reg_no": "ADMIN001",
        "password": os.getenv("ADMIN_DEFAULT_PASSWORD", "admin123"),
        "role": "admin",
    },
    {
        "name": "Dr. Priya Nair",
        "reg_no": "FAC001",
        "password": "faculty123",
        "role": "faculty",
    },
]

# Two simple ML experiments that require only the Python standard library
SEED_EXPERIMENTS = [
    {
        "number": 1,
        "title": "Simple Linear Regression (Standard Library)",
        "aim": "Implement simple linear regression using only the Python standard library to predict exam scores from study hours.",
        "description": (
            "Given a small dataset of study hours (x) and exam scores (y):\n"
            "x = [1, 2, 3, 4, 5]\n"
            "y = [52, 58, 65, 72, 79]\n\n"
            "Compute the best-fit line y = m * x + c using ordinary least squares, "
            "print the slope (m) and intercept (c), and predict the score for x = 6 hours."
        ),
        "algorithm": (
            "1. Store the paired lists x and y.\n"
            "2. Compute mean_x = sum(x) / len(x) and mean_y = sum(y) / len(y).\n"
            "3. Compute numerator = sum((xi - mean_x) * (yi - mean_y) for xi, yi in zip(x, y)).\n"
            "4. Compute denominator = sum((xi - mean_x) ** 2 for xi in x).\n"
            "5. Compute slope m = numerator / denominator and intercept c = mean_y - m * mean_x.\n"
            "6. Predict y_pred = m * 6 + c and print m, c, and y_pred rounded to 2 decimals."
        ),
    },
    {
        "number": 2,
        "title": "K-Nearest Neighbors Classifier (Standard Library)",
        "aim": "Implement a K-Nearest Neighbors (KNN) classifier using only math and collections from the Python standard library.",
        "description": (
            "Given labeled 2D points (height_cm, weight_kg) with class labels 'A' and 'B':\n"
            "train = [((155, 50), 'A'), ((160, 54), 'A'), ((162, 56), 'A'), "
            "((175, 74), 'B'), ((180, 78), 'B'), ((182, 82), 'B')]\n\n"
            "Using k = 3 and Euclidean distance, classify the query point (170, 68) "
            "and print the nearest neighbors and predicted class."
        ),
        "algorithm": (
            "1. Import math.dist (or math.sqrt) and collections.Counter.\n"
            "2. Define the training dataset and query point (170, 68) with k = 3.\n"
            "3. Compute Euclidean distance between the query point and every training point.\n"
            "4. Sort the pairs by distance in ascending order and take the first k items.\n"
            "5. Count the class labels among the k nearest neighbors using Counter.\n"
            "6. Select the most common label as the predicted class and print the result."
        ),
    },
]


def seed_users(db: Session) -> None:
    """Insert seeded admin and (when no faculty exist yet) demo faculty account."""
    has_faculty = db.query(User.id).filter(User.role == "faculty").first() is not None
    for entry in SEED_USERS:
        if entry["role"] == "faculty" and has_faculty:
            continue
        existing = db.query(User).filter(User.reg_no == entry["reg_no"]).first()
        if existing is None:
            db.add(
                User(
                    name=entry["name"],
                    reg_no=entry["reg_no"],
                    password_hash=hash_password(entry["password"]),
                    role=entry["role"],
                )
            )
    db.commit()


def seed_experiments(db: Session) -> None:
    """Insert seeded ML experiments if their experiment number does not exist."""
    faculty = db.query(User).filter(User.role == "faculty").order_by(User.id).first()
    if faculty is None:
        return

    for entry in SEED_EXPERIMENTS:
        existing = (
            db.query(Experiment)
            .filter(Experiment.number == entry["number"])
            .first()
        )
        if existing is None:
            db.add(
                Experiment(
                    number=entry["number"],
                    title=entry["title"],
                    aim=entry["aim"],
                    description=entry["description"],
                    algorithm=entry["algorithm"],
                    created_by=faculty.id,
                )
            )
    db.commit()
