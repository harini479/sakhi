import sys
import os
import argparse
import asyncio
from typing import List, Dict, Any

# Add the project root to sys.path
sys.path.append(os.getcwd())

import modules.hybrid_search as hs
from supabase import create_client

def main():
    parser = argparse.ArgumentParser(description="Test the Hybrid RAG search against Supabase.")
    parser.add_argument("query", type=str, nargs="?", default="How much does IVF cost?", help="The medical question to search for.")
    parser.add_argument("--url", type=str, help="Override Supabase URL (e.g. your personal account)")
    parser.add_argument("--key", type=str, help="Override Supabase Service Role Key")
    args = parser.parse_args()

    # MONKEYPATCH: If special credentials are provided, override the global async_supabase_rpc
    if args.url and args.key:
        print(f"[WARNING] Overriding default database with: {args.url}")
        try:
            temp_client = create_client(args.url, args.key)
            
            async def custom_rpc(function_name: str, params: Dict[str, Any]):
                res = temp_client.rpc(function_name, params=params).execute()
                if hasattr(res, "error") and res.error:
                    raise Exception(f"Personal Supabase RPC error: {res.error}")
                return res.data if hasattr(res, "data") else res
            
            # Patch the imported function in the hybrid_search module
            hs.async_supabase_rpc = custom_rpc
        except Exception as e:
            print(f"[ERROR] Failed to initialize custom Supabase client: {e}")
            sys.exit(1)
    
    from modules.hybrid_search import hybrid_search_query, format_hybrid_context, INTEGRITY_THRESHOLD

    # Configure logging to see the internal search details
    import logging
    logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')

    print("\n" + "="*50)
    print(f" TESTING HYBRID RAG")
    print(f" Query: '{args.query}'")
    print("="*50 + "\n")

    try:
        # 1. Execute Hybrid Search
        results, best_score = asyncio.run(hybrid_search_query(args.query))

        # 2. Display Results
        print(f"Best Fusion Score: {best_score:.4f}")
        print(f"Hard Gate Status: {'PASS' if best_score >= INTEGRITY_THRESHOLD else 'FAIL (Escalating to Expert)'}")
        print(f"Number of Hydrated Nodes: {len(results)}")
        
        print("\n--- RESULTS ---")
        if not results:
            print("No matches found.")
        else:
            for i, node in enumerate(results, 1):
                level = node.get("node_level", "UNKNOWN").upper()
                title = node.get("title", "No Title")
                node_id = node.get("node_id")
                print(f"{i}. [{level}] {title} (ID: {node_id})")

        # 3. Display Formatted Context
        print("\n" + "-"*30)
        print(" FINAL HYDRATED CONTEXT ")
        print("-"*30)
        print(format_hybrid_context(results, best_score))
        print("-" * 30 + "\n")

    except Exception as e:
        print(f"[ERROR] Error during search: {e}")
        print("\nEnsure you have created the following RPCs in Supabase SQL Editor:")
        print("1. match_sakhi_knowledge_nodes_vector")
        print("2. match_sakhi_knowledge_nodes_keyword")
        print("3. get_sakhi_nodes_by_ids")

if __name__ == "__main__":
    main()
