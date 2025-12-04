# utils.py
import pandas as pd
import numpy as np
from dateutil import parser
from pymongo import MongoClient
import json

# MongoDB connection
try:
    mongo_client = MongoClient('mongodb://localhost:27017/', serverSelectionTimeoutMS=2000)
    mongo_client.server_info()  # Test connection
    db = mongo_client['sales_dashboard']
    sales_collection = db['sales_data']
    MONGO_CONNECTED = True
    print("✓ MongoDB connected successfully")
except Exception as e:
    MONGO_CONNECTED = False
    print(f"⚠ MongoDB not available: {e}")

def load_and_prepare(file_list):
    """
    Read CSVs, concatenate, and enhance with synthetic business dimensions.
    
    Actual CSV columns: fSalesPrimaryKey, ProductID, SalesRepID, Location, Date, Units, 
                        PercentOfStandardCost, RevenueDiscount
    """
    dfs = []
    for f in file_list:
        df = pd.read_csv(f, low_memory=False)
        df["source_file"] = f
        dfs.append(df)
    
    df = pd.concat(dfs, ignore_index=True)
    
    # Normalize column names
    df.columns = [c.strip() for c in df.columns]
    
    # Parse Date column - extract year from filename if date parsing fails
    df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
    
    # Extract year from source file for records with invalid dates
    def extract_year_from_file(source_file):
        if pd.isna(source_file):
            return 2014
        if '2014' in str(source_file):
            return 2014
        elif '2015' in str(source_file):
            return 2015
        elif '2016' in str(source_file):
            return 2016
        elif '2017' in str(source_file):
            return 2017
        return 2014
    
    # Add year/month fields
    df["Year"] = df["Date"].dt.year
    # Fill missing years from filename
    mask = df["Year"].isna()
    df.loc[mask, "Year"] = df.loc[mask, "source_file"].apply(extract_year_from_file)
    
    # For rows without valid dates, create synthetic dates based on year
    date_mask = df["Date"].isna()
    if date_mask.any():
        year_vals = df.loc[date_mask, "Year"].astype(int).astype(str)
        df.loc[date_mask, "Date"] = pd.to_datetime(year_vals + "-06-15", format="%Y-%m-%d")
    
    df["Month"] = df["Date"].dt.month
    df["MonthName"] = df["Date"].dt.strftime("%b")
    df["OrderMonth"] = df["Date"].dt.to_period("M").astype(str)
    
    # Rename Date to InvoiceDate for consistency
    df["InvoiceDate"] = df["Date"]
    
    # Create synthetic business dimensions from available data
    # Map ProductID to Product/Category
    product_mapping = {
        1: ("Widget A", "Electronics"), 2: ("Widget B", "Electronics"), 3: ("Gadget X", "Gadgets"),
        4: ("Gadget Y", "Gadgets"), 5: ("Tool Pro", "Tools"), 6: ("Tool Lite", "Tools"),
        7: ("Device M", "Devices"), 8: ("Device N", "Devices"), 9: ("Part Alpha", "Parts"),
        10: ("Part Beta", "Parts"), 11: ("Component Z", "Components"), 12: ("Component Q", "Components"),
    }
    df["Product"] = df["ProductID"].map(lambda x: product_mapping.get(x % 12 + 1, ("Unknown Product", "Other"))[0])
    df["Category"] = df["ProductID"].map(lambda x: product_mapping.get(x % 12 + 1, ("Unknown Product", "Other"))[1])
    
    # Generate regions based on SalesRepID for better distribution
    def get_region(sales_rep_id):
        if pd.isna(sales_rep_id):
            return "Central"
        rep_mod = int(sales_rep_id) % 10
        regions_list = ["North", "South", "East", "West", "Central", "Northeast", "Northwest", "Southeast", "Southwest", "Midwest"]
        return regions_list[rep_mod]
    
    df["Region"] = df["SalesRepID"].apply(get_region)
    
    # Map SalesRepID to Channel (Sales Rep -> Channel)
    def get_channel(sales_rep_id):
        if pd.isna(sales_rep_id):
            return "Unknown"
        rep_mod = int(sales_rep_id) % 4
        channels = ["Direct", "Online", "Retail", "Partner"]
        return channels[rep_mod]
    
    df["Channel"] = df["SalesRepID"].apply(get_channel)
    
    # Calculate Revenue using Units, PercentOfStandardCost, and RevenueDiscount
    base_price = 100  # Base unit price
    df["Revenue"] = (
        df["Units"] * base_price * 
        df["PercentOfStandardCost"] * 
        (1 - df["RevenueDiscount"])
    )
    df["Revenue"] = pd.to_numeric(df["Revenue"], errors="coerce").fillna(0)
    
    # Convert Units to numeric
    df["Units"] = pd.to_numeric(df["Units"], errors="coerce").fillna(1)
    
    # Push ALL records to MongoDB with year field
    if MONGO_CONNECTED:
        try:
            # Prepare documents for MongoDB - ALL RECORDS
            documents = []
            for _, row in df.iterrows():
                try:
                    year = int(row["Year"]) if not pd.isna(row["Year"]) else 2014
                    month = int(row["Month"]) if not pd.isna(row["Month"]) else 6
                    
                    doc = {
                        "fSalesPrimaryKey": int(row["fSalesPrimaryKey"]),
                        "ProductID": int(row["ProductID"]),
                        "Product": str(row["Product"]),
                        "Category": str(row["Category"]),
                        "Region": str(row["Region"]),
                        "Channel": str(row["Channel"]),
                        "SalesRepID": int(row["SalesRepID"]),
                        "Location": str(row["Location"]),
                        "Date": row["InvoiceDate"],
                        "Year": year,
                        "Month": month,
                        "MonthName": str(row["MonthName"]),
                        "Units": float(row["Units"]),
                        "Revenue": float(row["Revenue"]),
                        "PercentOfStandardCost": float(row["PercentOfStandardCost"]),
                        "RevenueDiscount": float(row["RevenueDiscount"]),
                        "OrderMonth": str(row["OrderMonth"]),
                        "source_file": str(row["source_file"]),
                    }
                    documents.append(doc)
                except Exception as row_error:
                    continue
            
            # Clear existing data and insert ALL new documents
            sales_collection.delete_many({})
            if documents:
                result = sales_collection.insert_many(documents)
                print(f"✓ Pushed {len(documents)} records to MongoDB")
            else:
                print("⚠ No valid documents to push to MongoDB")
        except Exception as e:
            print(f"⚠ Error pushing to MongoDB: {e}")
    
    return df

def get_metadata(df):
    """Return available filter values and basic metadata"""
    return {
        "years": sorted([int(y) for y in df["Year"].dropna().unique() if not pd.isna(y)]),
        "regions": sorted([str(x) for x in df["Region"].dropna().unique() if x]),
        "categories": sorted([str(x) for x in df["Category"].dropna().unique() if x]),
        "channels": sorted([str(x) for x in df["Channel"].dropna().unique() if x]),
        "columns": list(df.columns),
        "total_rows": int(len(df)),
        "mongo_connected": MONGO_CONNECTED
    }

def parse_list_param(val):
    """Parse comma-separated parameter values"""
    if not val:
        return None
    if isinstance(val, list):
        return val
    return [v.strip() for v in str(val).split(",") if v.strip()]

def filter_df(df, params):
    """Apply all filters to dataframe"""
    df2 = df.copy()
    
    # Filter by years
    years = parse_list_param(params.get("years"))
    if years:
        years = [int(y) for y in years]
        df2 = df2[df2["Year"].isin(years)]
    
    # Filter by regions
    regions = parse_list_param(params.get("regions"))
    if regions:
        df2 = df2[df2["Region"].isin(regions)]
    
    # Filter by categories
    cats = parse_list_param(params.get("categories"))
    if cats:
        df2 = df2[df2["Category"].isin(cats)]
    
    # Filter by channels
    ch = parse_list_param(params.get("channels"))
    if ch:
        df2 = df2[df2["Channel"].isin(ch)]
    
    # Filter by date range
    sd = params.get("start_date")
    ed = params.get("end_date")
    if sd:
        try:
            sd_parsed = pd.to_datetime(sd)
            df2 = df2[df2["InvoiceDate"] >= sd_parsed]
        except:
            pass
    if ed:
        try:
            ed_parsed = pd.to_datetime(ed)
            df2 = df2[df2["InvoiceDate"] <= ed_parsed]
        except:
            pass
    
    return df2

def build_dashboard_payload(df, top_n=10):
    """
    Build all chart data in a single payload to minimize round-trips.
    Filters out NaN/NaT values to prevent rendering issues.
    """
    payload = {}

    # Ensure we have data
    if len(df) == 0:
        return {
            "timeseries_month": {"x": [], "y": []},
            "revenue_by_category": {"labels": [], "values": []},
            "revenue_by_region": {"labels": [], "values": []},
            "top_products": {"products": [], "revenue": [], "units": []},
            "units_over_time": {"x": [], "y": []},
            "aov_over_time": {"x": [], "y": []},
            "revenue_histogram": {"bins": [], "counts": []},
            "channel_pie": {"labels": [], "values": []},
            "rev_units_scatter": {"revenue": [], "units": [], "products": []},
            "seasonal_heatmap": {"months": [], "years": [], "values": []},
            "row_count": 0
        }

    # Timeseries - monthly revenue
    ts = df.groupby("OrderMonth", as_index=False).agg({"Revenue": "sum", "Units": "sum"}).sort_values("OrderMonth")
    # Filter out NaT
    ts = ts[ts["OrderMonth"] != "NaT"]
    if len(ts) > 0:
        payload["timeseries_month"] = {
            "x": ts["OrderMonth"].tolist(),
            "y": ts["Revenue"].fillna(0).round(2).tolist()
        }
    else:
        payload["timeseries_month"] = {"x": [], "y": []}

    # Revenue by category
    cat = df.groupby("Category", as_index=False).agg({"Revenue": "sum"}).sort_values("Revenue", ascending=False)
    cat = cat[cat["Revenue"] > 0]
    if len(cat) > 0:
        payload["revenue_by_category"] = {
            "labels": cat["Category"].fillna("Unknown").tolist(),
            "values": cat["Revenue"].round(2).tolist()
        }
    else:
        payload["revenue_by_category"] = {"labels": [], "values": []}

    # Revenue by region
    reg = df.groupby("Region", as_index=False).agg({"Revenue": "sum"}).sort_values("Revenue", ascending=False)
    reg = reg[reg["Revenue"] > 0]
    if len(reg) > 0:
        payload["revenue_by_region"] = {
            "labels": reg["Region"].fillna("Unknown").tolist(),
            "values": reg["Revenue"].round(2).tolist()
        }
    else:
        payload["revenue_by_region"] = {"labels": [], "values": []}

    # Top products
    top = df.groupby("Product", as_index=False).agg({"Revenue": "sum", "Units": "sum"}).sort_values("Revenue", ascending=False).head(top_n)
    top = top[top["Revenue"] > 0]
    if len(top) > 0:
        payload["top_products"] = {
            "products": top["Product"].tolist(),
            "revenue": top["Revenue"].round(2).tolist(),
            "units": top["Units"].round(0).astype(int).tolist()
        }
    else:
        payload["top_products"] = {"products": [], "revenue": [], "units": []}

    # Units over time
    units_ts = df.groupby("OrderMonth", as_index=False).agg({"Units": "sum"}).sort_values("OrderMonth")
    # Filter out NaT
    units_ts = units_ts[units_ts["OrderMonth"] != "NaT"]
    if len(units_ts) > 0:
        payload["units_over_time"] = {
            "x": units_ts["OrderMonth"].tolist(),
            "y": units_ts["Units"].fillna(0).astype(int).tolist()
        }
    else:
        payload["units_over_time"] = {"x": [], "y": []}

    # Average order value by month
    orders_per_month = df.groupby("OrderMonth", as_index=False).agg({"Revenue": "sum", "InvoiceDate": "count"}).rename(columns={"InvoiceDate": "OrderCount"})
    orders_per_month["AOV"] = (orders_per_month["Revenue"] / orders_per_month["OrderCount"]).fillna(0).round(2)
    # Filter out NaT
    orders_per_month = orders_per_month[orders_per_month["OrderMonth"] != "NaT"]
    if len(orders_per_month) > 0:
        payload["aov_over_time"] = {
            "x": orders_per_month["OrderMonth"].tolist(),
            "y": orders_per_month["AOV"].tolist()
        }
    else:
        payload["aov_over_time"] = {"x": [], "y": []}

    # Revenue distribution histogram
    rev_clean = df["Revenue"].dropna()
    rev_clean = rev_clean[rev_clean > 0]
    if len(rev_clean) > 1:
        hist_vals = np.histogram(rev_clean, bins=20)
        payload["revenue_histogram"] = {
            "bins": [float(x) for x in hist_vals[1].tolist()],
            "counts": [int(x) for x in hist_vals[0].tolist()]
        }
    else:
        payload["revenue_histogram"] = {"bins": [], "counts": []}

    # Channel pie
    ch = df.groupby("Channel", as_index=False).agg({"Revenue": "sum"}).sort_values("Revenue", ascending=False)
    ch = ch[ch["Revenue"] > 0]
    if len(ch) > 0:
        payload["channel_pie"] = {
            "labels": ch["Channel"].fillna("Unknown").tolist(),
            "values": ch["Revenue"].round(2).tolist()
        }
    else:
        payload["channel_pie"] = {"labels": [], "values": []}

    # Revenue vs Units scatter sample
    sample = df[["Revenue", "Units", "Product"]].dropna()
    sample = sample[sample["Revenue"] > 0]
    if len(sample) > 2000:
        sample = sample.sample(n=2000, random_state=1)
    if len(sample) > 0:
        payload["rev_units_scatter"] = {
            "revenue": sample["Revenue"].round(2).tolist(),
            "units": sample["Units"].round(0).astype(int).tolist(),
            "products": sample["Product"].tolist()
        }
    else:
        payload["rev_units_scatter"] = {"revenue": [], "units": [], "products": []}

    # Monthly seasonal heatmap
    try:
        pivot = df.pivot_table(index="MonthName", columns="Year", values="Revenue", aggfunc="sum")
        pivot = pivot.reindex(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])
        pivot = pivot.fillna(0)
        if len(pivot) > 0 and len(pivot.columns) > 0:
            payload["seasonal_heatmap"] = {
                "months": pivot.index.tolist(),
                "years": [int(x) for x in pivot.columns.tolist()],
                "values": pivot.values.tolist()
            }
        else:
            payload["seasonal_heatmap"] = {"months": [], "years": [], "values": []}
    except Exception as e:
        payload["seasonal_heatmap"] = {"months": [], "years": [], "values": []}

    return payload


