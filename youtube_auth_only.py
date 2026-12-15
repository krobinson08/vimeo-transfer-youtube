#!/bin/python3

import argparse
import os
import sys
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www." + "googleapis.com" + "/auth/youtube.upload"]

def main():
    parser = argparse.ArgumentParser(
        description="Print OAuth URL to generate token.json without opening a browser."
    )
    parser.add_argument(
        "-s",
        "--secrets",
        default="client_secrets.json",
        help="Path to client_secrets.json (default: client_secrets.json)",
    )
    parser.add_argument(
        "-t",
        "--token",
        default="token.json",
        help="Output path for token.json (default: token.json)",
    )
    parser.add_argument(
        "-p",
        "--port",
        type=int,
        default=8080,
        help="Local callback port (default: 8080)",
    )
    args = parser.parse_args()

    if not os.path.exists(args.secrets):
        print(f"Error: '{args.secrets}' not found.")
        sys.exit(1)

    creds = None
    if os.path.exists(args.token):
        creds = Credentials.from_authorized_user_file(args.token, SCOPES)

    if creds and creds.valid:
        print(f"'{args.token}' is already valid. No action needed.")
        return

    if creds and creds.expired and creds.refresh_token:
        print("Refreshing existing expired token...")
        creds.refresh(Request())
    else:
        flow = InstalledAppFlow.from_client_secrets_file(args.secrets, SCOPES)
        # Prints the authorization URL to the terminal without launching a browser
        creds = flow.run_local_server(
            port=args.port,
            open_browser=False,
            prompt="consent",
        )

    with open(args.token, "w", encoding="utf-8") as token_file:
        token_file.write(creds.to_json())

    print(f"\nSuccess! Credentials saved to '{args.token}'.")

if __name__ == "__main__":
    main()
