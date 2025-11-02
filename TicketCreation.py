import streamlit as st
import requests
from datetime import datetime
import json
import random
import pandas as pd

# Page configuration
st.set_page_config(
    page_title="Ticket Management System",
    page_icon="🎫",
    layout="centered"
)

# Custom CSS for better styling
st.markdown("""
    <style>
    .main {
        padding: 2rem;
    }
    .stButton>button {
        width: 100%;
        background-color: #4CAF50;
        color: white;
        font-weight: bold;
        padding: 0.75rem;
        border-radius: 8px;
        border: none;
        font-size: 16px;
    }
    .stButton>button:hover {
        background-color: #45a049;
    }
    .success-box {
        padding: 1rem;
        background-color: #d4edda;
        border: 1px solid #c3e6cb;
        border-radius: 8px;
        color: #155724;
        margin: 1rem 0;
    }
    .error-box {
        padding: 1rem;
        background-color: #f8d7da;
        border: 1px solid #f5c6cb;
        border-radius: 8px;
        color: #721c24;
        margin: 1rem 0;
    }
    h1 {
        color: #2c3e50;
        text-align: center;
        padding-bottom: 1rem;
        border-bottom: 3px solid #4CAF50;
        margin-bottom: 2rem;
    }
    .response-section {
        margin-top: 2rem;
        padding: 1.5rem;
        background-color: #f8f9fa;
        border-radius: 8px;
        border: 1px solid #dee2e6;
    }
    </style>
""", unsafe_allow_html=True)

# Title
st.title("🎫 Ticket Management System")

# Initialize session state for ticket counter
if 'ticket_counter' not in st.session_state:
    st.session_state.ticket_counter = random.randint(1000, 9999)

# Initialize session state for webhook response
if 'webhook_response' not in st.session_state:
    st.session_state.webhook_response = None

# Function to generate ticket number
def generate_ticket_number():
    st.session_state.ticket_counter += 1
    return f"TKT-{st.session_state.ticket_counter}"

# Function to send data to n8n webhook
def send_to_webhook(ticket_data):
    webhook_url = "http://localhost:5678/webhook-test/42fe05cc-ce53-49d7-8e1d-84fdb1a338da"
    try:
        response = requests.post(
            webhook_url,
            json=ticket_data,
            headers={'Content-Type': 'application/json'},
            timeout=10
        )
        return response.status_code == 200, response
    except requests.exceptions.RequestException as e:
        return False, str(e)

# Function to flatten nested dictionary for display
def flatten_dict(d, parent_key='', sep='_'):
    items = []
    for k, v in d.items():
        new_key = f"{parent_key}{sep}{k}" if parent_key else k
        if isinstance(v, dict):
            items.extend(flatten_dict(v, new_key, sep=sep).items())
        elif isinstance(v, list):
            items.append((new_key, json.dumps(v)))
        else:
            items.append((new_key, v))
    return dict(items)

# Create form
with st.form("ticket_form"):
    st.subheader("📝 Raise a New Ticket")
    
    # User Name
    user_name = st.text_input(
        "User Name*",
        placeholder="Enter your full name",
        help="Please provide your full name"
    )
    
    # Application Name
    application_name = st.text_input(
        "Application Name*",
        placeholder="e.g., CRM System, Inventory App",
        help="Name of the application where you're facing the issue"
    )
    
    # Priority
    priority = st.selectbox(
        "Priority*",
        options=["", "Low", "Medium", "High", "Critical"],
        help="Select the urgency level of your issue"
    )
    
    # Issue Description
    issue_description = st.text_area(
        "Issue Description*",
        placeholder="Describe the issue in detail...",
        height=150,
        help="Provide a detailed description of the problem you're experiencing"
    )
    
    # Submit button
    submitted = st.form_submit_button("🚀 Submit Ticket")
    
    if submitted:
        # Validation
        if not user_name or not application_name or not priority or priority == "" or not issue_description:
            st.error("⚠️ Please fill in all required fields marked with *")
        else:
            # Generate ticket data
            ticket_number = generate_ticket_number()
            current_datetime = datetime.now()
            
            ticket_data = {
                "ticket_number": ticket_number,
                "user_name": user_name,
                "application_name": application_name,
                "priority": priority,
                "issue_description": issue_description,
                "date": current_datetime.strftime("%Y-%m-%d"),
                "time": current_datetime.strftime("%H:%M:%S"),
                "timestamp": current_datetime.isoformat()
            }
            
            # Send to webhook
            with st.spinner("Submitting ticket..."):
                success, response = send_to_webhook(ticket_data)
            
            if success:
                st.markdown(f"""
                    <div class="success-box">
                        <h3>✅ Ticket Submitted Successfully!</h3>
                        <p><strong>Ticket Number:</strong> {ticket_number}</p>
                        <p><strong>Date:</strong> {ticket_data['date']}</p>
                        <p><strong>Time:</strong> {ticket_data['time']}</p>
                        <p>Your ticket has been logged and sent to the support team.</p>
                    </div>
                """, unsafe_allow_html=True)
                
                # Store the webhook response
                try:
                    st.session_state.webhook_response = response.json()
                except:
                    st.session_state.webhook_response = {
                        "status_code": response.status_code,
                        "response_text": response.text
                    }
            else:
                st.markdown(f"""
                    <div class="error-box">
                        <h3>❌ Error Submitting Ticket</h3>
                        <p>There was an error sending your ticket to the webhook.</p>
                        <p><strong>Error Details:</strong> {response}</p>
                        <p>Your ticket number is: <strong>{ticket_number}</strong></p>
                        <p>Please contact your system administrator.</p>
                    </div>
                """, unsafe_allow_html=True)
                st.session_state.webhook_response = None

# Display webhook response in tabulated form
if st.session_state.webhook_response is not None:
    st.markdown("---")
    st.markdown("""
        <div class="response-section">
            <h2 style="color: #2c3e50; margin-bottom: 1rem;">📊 Webhook Response</h2>
        </div>
    """, unsafe_allow_html=True)
    
    # Flatten the response if it's nested
    flattened_response = flatten_dict(st.session_state.webhook_response)
    
    # Convert to DataFrame for better display
    df = pd.DataFrame([flattened_response]).T
    df.columns = ['Value']
    df.index.name = 'Field'
    
    # Display as a table
    st.dataframe(
        df,
        use_container_width=True,
        height=min(400, len(df) * 35 + 38)
    )
    
    # Also show raw JSON in an expander
    with st.expander("🔍 View Raw JSON Response"):
        st.json(st.session_state.webhook_response)
    
    # Clear response button
    if st.button("🗑️ Clear Response"):
        st.session_state.webhook_response = None
        st.rerun()

# Information section
st.markdown("---")
st.markdown("""
    <div style='text-align: center; color: #666; padding: 1rem;'>
        <p><strong>Need Help?</strong></p>
        <p>Contact support team for urgent issues</p>
    </div>
""", unsafe_allow_html=True)