# CodeRace - Technical Documentation

## 1. Project Overview

CodeRace is a real-time competitive programming
platform that allows two players to compete in
algorithmic challenges, debugging and optimization.

## 2. System Architecture

The system consists of five major components:

- Frontend User Interface
- Database and REST API
- Problem Bank and Quality Assurance
- Code Execution Engine
- Real-Time Communication Engine

## 3. Technology Stack

| Component | Technology |
|---|---|
| Frontend | HTML5, Tailwind CSS, JavaScript |
| Code Editor | Monaco Editor |
| Backend | Python, FastAPI |
| Database | MySQL |
| Real-Time Communication | WebSockets |
| Code Execution | Docker |
| Problem Storage | JSON |
| Testing | Pytest |
| Version Control | GitHub |

## 4. Database Design

The relational database contains four main tables:

- Users: Account information and Elo ratings.
- Problems: Coding challenge descriptions.
- Testcases: Inputs and expected outputs.
- Matches: Competition results and rating changes.

## 5. Problem Bank

The problem bank is stored in:

backend/database/problems.json

It contains 15 coding challenges:

- 5 Easy problems
- 5 Medium problems
- 5 Hard problems

The challenges include 113 validated test cases,
consisting of 30 visible and 83 hidden tests.

## 6. Problem Structure

Each coding challenge contains:

- Unique identifier
- Title and description
- Difficulty level
- Game mode
- Function name
- Starter code
- Reference solution
- Execution limits
- Visible and hidden test cases

## 7. Game Modes

- Speed Duel: Solve algorithmic problems.
- Bug Hunt: Identify and correct logical errors.
- Optimization Battle: Improve algorithm efficiency.

## 8. Application Workflow

1. The user registers or logs in.
2. The user enters the matchmaking queue.
3. Two players are assigned to a match.
4. Both players receive a coding challenge.
5. The submitted solutions are evaluated.
6. Match results are communicated to both players.
7. Elo ratings and match history are updated.

## 9. Rating System

The Elo rating system measures player performance.

| Rank | Rating |
|---|---|
| Bronze | 0 - 1199 |
| Silver | 1200 - 1499 |
| Gold | 1500 - 1799 |
| Diamond | 1800+ |

The initial rating for each new player is 1000.

## 10. Repository Structure

| Branch | Responsibility |
|---|---|
| feature/frontend-ui | User interface |
| feature/database-api | Database and backend API |
| feature/content-qa | Problems and quality assurance |
| feature/sandbox | Code execution engine |
| feature/realtime-engine | Real-time communication |
| main | Project integration |

## 11. Quality Assurance

Problem definitions, reference solutions and
expected test results have been validated.

System-wide functional testing will be completed
after all components are integrated.

## 12. Development Status

The individual project components are maintained
in separate GitHub branches.

Final integration, system testing and documentation
review are pending.

## 13. Prepared By

Danial Sarikhani
Student ID: 22214592
Content and Quality Assurance
CodeRace Capstone Project
